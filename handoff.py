"""handoff.lock | Offline, explicit input checks for the next agent. MIT."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import sys
import tempfile

VERSION = "0.1.0"
LOCK = "handoff.lock"
LIMIT = 16 * 1024 * 1024


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def identity(record):
    """Bind dependent steps to exactly the reviewed upstream record."""
    return hashlib.sha256(canonical(record)).hexdigest()


def task_name(name):
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", name):
        raise ValueError("use a short task name such as parse or build-2")
    return name


def relative(name):
    if (not isinstance(name, str) or not name or PureWindowsPath(name).drive
            or "\\" in name or ":" in name or not name.isprintable()):
        raise ValueError("use a printable, relative, slash-separated file path")
    for part in name.split("/"):
        if (part in ("", ".", "..") or part.endswith((" ", ".")) or
                part.casefold() in (".git", LOCK, LOCK + ".writing") or
                re.fullmatch(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", part, re.I)):
            raise ValueError("invalid or reserved path component in " + ascii(name))
    return name


def local_file(root, name):
    current = root
    for part in name.split("/"):
        current = current / part
        info = current.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
            raise OSError("links are not inputs")
    if not stat.S_ISREG(info.st_mode):
        raise OSError("expected a regular file")
    return current


def stamp(s):
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def fingerprint(root, name):
    p = local_file(root, relative(name))
    digest = hashlib.sha256()
    with p.open("rb") as f:
        initial = stamp(os.fstat(f.fileno()))
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
        if initial != stamp(os.fstat(f.fileno())) or initial != stamp(p.lstat()):
            raise OSError("file changed during read")
    return digest.hexdigest()


def unique_dict(items):
    obj = {}
    for key, value in items:
        if key in obj:
            raise ValueError("duplicate JSON field")
        obj[key] = value
    return obj


def ordering(tasks, targets=None):
    """Topological order for the requested dependency closure, without recursion."""
    done, active, ordered = set(), set(), []
    for name in sorted(tasks if targets is None else targets):
        stack = [(name, False)]
        while stack:
            task, exiting = stack.pop()
            if task not in tasks:
                raise ValueError("unknown task " + ascii(task))
            if exiting:
                done.add(task)
                active.remove(task)
                ordered.append(task)
            elif task in active:
                raise ValueError("circular dependency at " + task)
            elif task not in done:
                active.add(task)
                stack.append((task, True))
                stack.extend((dep, False) for dep in sorted(tasks[task]["after"], reverse=True))
    return ordered


def validate(obj):
    if (not isinstance(obj, dict) or set(obj) != {"version", "tasks"} or
            type(obj["version"]) is not int or obj["version"] != 1 or
            not isinstance(obj["tasks"], dict) or not obj["tasks"]):
        raise ValueError("expected a nonempty version 1 handoff.lock")
    tasks = obj["tasks"]
    for name, row in tasks.items():
        task_name(name)
        if not isinstance(row, dict) or set(row) != {"inputs", "after"}:
            raise ValueError("invalid task record")
        for field, check in (("inputs", relative), ("after", task_name)):
            if not isinstance(row[field], dict):
                raise ValueError("invalid " + field)
            for key, digest in row[field].items():
                check(key)
                if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
                    raise ValueError("invalid digest")
        if not row["inputs"] and not row["after"]:
            raise ValueError("a task needs inputs or dependencies")
    ordering(tasks)
    return tasks


def load(root, allow_new=False):
    try:
        p = local_file(root, LOCK)
    except FileNotFoundError:
        if allow_new:
            return {}
        raise ValueError("no handoff.lock here. Run pin first") from None
    with p.open("rb") as f:
        data = f.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("lock exceeds 16 MiB")
    return validate(json.loads(data.decode("utf8"), object_pairs_hook=unique_dict))


def evaluate(root, tasks, targets=None):
    results, files, versions = {}, {}, {}
    for name in ordering(tasks, targets):
        item = tasks[name]
        drift, blocked, revised = [], [], []
        for path, old in sorted(item["inputs"].items()):
            if path not in files:
                try:
                    files[path] = fingerprint(root, path)
                except FileNotFoundError:
                    files[path] = "missing"
                except OSError:
                    files[path] = "unreadable"
            actual = files[path]
            if actual != old:
                reason = actual if actual in {"missing", "unreadable"} else "changed"
                drift.append({"path": path, "reason": reason})
        for parent, old in sorted(item["after"].items()):
            if results[parent]["status"] != "ok":
                blocked.append(parent)
            if versions[parent] != old:
                revised.append(parent)
        versions[name] = identity(item)
        state = "stale" if drift or revised else "blocked" if blocked else "ok"
        results[name] = dict(status=state, inputs=drift, blocked_by=blocked, repinned=revised)
    return {"status": "ok" if all(r["status"] == "ok" for r in results.values()) else "review",
            "checked_files": len(files), "tasks": results}


@contextmanager
def writer(root):
    busy = root / (LOCK + ".writing")
    try:
        fd = os.open(busy, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise ValueError("writer active or interrupted; inspect handoff.lock.writing") from None
    try:
        with os.fdopen(fd, "wb") as stream:
            yield stream
        os.replace(busy, root / LOCK)
    except BaseException:
        busy.unlink(missing_ok=True)
        raise


def pin(root, name, inputs, after=(), replace=False):
    task_name(name)
    with writer(root) as stream:
        tasks = load(root, allow_new=True)
        if name in tasks and not replace:
            raise ValueError("task exists; review it first, then use --replace with the full input list")
        parents = sorted(set(task_name(k) for k in after))
        if evaluate(root, tasks, parents)["status"] != "ok":
            raise ValueError("upstream task needs review first")
        files = {}
        for path in sorted(set(inputs)):
            key = relative(path)
            try:
                files[key] = fingerprint(root, key)
            except OSError:
                raise ValueError("cannot pin " + ascii(key) + " (missing, linked, unstable or non-file)") from None
        tasks[name] = {"inputs": files, "after": {k: identity(tasks[k]) for k in parents}}
        obj = {"version": 1, "tasks": tasks}
        validate(obj)
        data = (json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode()
        if len(data) > LIMIT:
            raise ValueError("lock exceeds 16 MiB")
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    return dict(status="pinned", task=name, inputs=len(files), after=parents)


def describe(result):
    if result["status"] == "pinned":
        print("PINNED   {task}  ({inputs} direct inputs)".format(**result))
        return
    for name, row in result["tasks"].items():
        notes = [d["reason"] + " " + d["path"] for d in row["inputs"]]
        notes.extend("review " + p for p in row["blocked_by"])
        notes.extend("new baseline " + p for p in row["repinned"])
        print((row["status"].upper().ljust(9) + name + "  " + ", ".join(notes)).rstrip())


def demo():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "sample.csv").write_text("count\n12\n")
        (root / "logo.svg").write_text("<svg/>")
        pin(root, "analyze", ["sample.csv"])
        pin(root, "publish", [], ["analyze"])
        pin(root, "design", ["logo.svg"])
        (root / "sample.csv").write_text("count\n21\n")
        return evaluate(root, load(root))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check handoff inputs before resuming work.")
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pin", help="record a reviewed set of inputs")
    p.add_argument("name")
    p.add_argument("inputs", nargs="*", help="explicit files relative to the working directory")
    p.add_argument("--after", action="append", default=[], metavar="TASK")
    p.add_argument("--replace", action="store_true", help="replace the named task's entire record")
    c = sub.add_parser("check", help="check all tasks or a subset and its prerequisites")
    c.add_argument("names", nargs="*")
    d = sub.add_parser("demo", help="simulate a stale handoff in a temporary directory")
    for command in (p, c, d):
        command.add_argument("--json", action="store_true")
    a = parser.parse_args(argv)
    try:
        root = Path.cwd()
        if a.cmd == "demo":
            result = demo()
        elif a.cmd == "pin":
            result = pin(root, a.name, a.inputs, a.after, a.replace)
        else:
            result = evaluate(root, load(root), a.names or None)
        if a.json:
            print(canonical(result).decode())
        else:
            describe(result)
        return int(a.cmd == "check" and result["status"] == "review")
    except (OSError, ValueError, RecursionError) as error:
        msg = str(error) if isinstance(error, ValueError) else "I/O error or too much nesting"
        print(json.dumps({"status": "error", "error": msg}) if a.json else "error: " + msg,
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

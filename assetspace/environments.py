"""Owner-reviewed environment inventories. Never import a project's code or run a package manager."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from .model import encode, key, normalize

INDEX = "runtime-index"
LABEL = "runtime-index-v1"
FILES = {
    "python": ("pyproject.toml", "poetry.lock", "uv.lock", "Pipfile", "Pipfile.lock",
               "setup.cfg", "setup.py", ".python-version"),
    "node": ("package.json", "yarn.lock", "npm-shrinkwrap.json", "package-lock.json",
             "pnpm-lock.yaml", "bun.lock", "bun.lockb", ".nvmrc", ".node-version"),
}


def real(path):
    if not path.is_absolute() or path.resolve(strict=True) != path or not path.is_dir():
        raise ValueError("expected an absolute, real directory")
    return path


def regular(path, limit):
    """Refuse links, special files and oversized files. Never include raw file text in reports."""
    s = path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_size > limit:
        raise ValueError("unsupported metadata file")
    with path.open("rb") as fp:
        if not os.path.samestat(s, os.fstat(fp.fileno())):
            raise ValueError("metadata replaced")
        raw = fp.read(limit + 1)
        if len(raw) != s.st_size or s.st_mtime_ns != os.fstat(fp.fileno()).st_mtime_ns:
            raise ValueError("metadata changed during scan")
    return raw


def manifests(folder, kind):
    names = set(FILES[kind])
    if kind == "python":
        names.update(p.name for p in folder.glob("requirements*.txt"))
    return {n: hashlib.sha256(regular(folder / n, 32 << 20)).hexdigest()
            for n in sorted(names) if os.path.lexists(folder / n)}


def python_details(env):
    cfg = regular(env / "pyvenv.cfg", 65536)
    version = re.search(rb"(?m)^version(?:_info)?\s*=\s*([0-9]+\.[0-9]+(?:\.[0-9]+)?)", cfg)
    if not version:
        raise ValueError("unknown Python version")
    version = version[1].decode()
    binary = real(env / "bin") / "python"
    site = real(env / "lib" / ("python" + ".".join(version.split(".")[:2])) / "site-packages")
    packages = sorted(p.name[:-10] for p in site.glob("*.dist-info")
                      if not p.is_symlink() and p.is_dir())
    linked = binary.is_file() and os.access(binary, os.X_OK)
    return dict(version=version, packages=packages,
                interpreter=str(binary) if linked else None,
                binary=str(binary.resolve()) if linked else None)


def node_details(env):
    packages, links = [], 0
    for item in env.iterdir():
        if item.name.startswith("."):
            continue
        if item.name.startswith("@"):
            if item.is_symlink() or not item.is_dir():
                links += 1
                continue
            children = item.iterdir()
        else:
            children = [item]
        for p in children:
            package = p
            if p.is_symlink():
                # pnpm places local copies inside the same environment. Never open
                # metadata from arbitrary linked repositories or global stores.
                try:
                    package = p.resolve(strict=True)
                except (OSError, RuntimeError):
                    links += 1
                    continue
                if env / ".pnpm" not in package.parents:
                    links += 1
                    continue
            manifest = package / "package.json"
            if not manifest.is_file():
                continue
            meta = json.loads(regular(manifest, 2 << 20))
            v = meta.get("version") if isinstance(meta, dict) else None
            if isinstance(v, str) and re.fullmatch(r"[\w.+-]{1,100}", v):
                packages.append(str(p.relative_to(env)) + "@" + v)
    locks = {n: hashlib.sha256(regular(env / n, 32 << 20)).hexdigest()
             for n in (".package-lock.json", ".modules.yaml", ".yarn-integrity")
             if os.path.lexists(env / n)}
    return dict(packages=sorted(packages), uninspected_links=links, install_markers=locks)


def inspect(root, entry):
    if not isinstance(entry, dict) or set(entry) - {"path", "fallback", "review"}:
        raise ValueError("invalid inventory entry")
    if type(entry.get("review", False)) is not bool or not isinstance(entry.get("path"), str):
        raise ValueError("invalid path or review flag")
    env = real(Path(entry["path"]).expanduser())
    kind = "node" if env.name == "node_modules" else "python"
    fallback = entry.get("fallback")
    if kind == "python":
        details = python_details(env)
        if fallback is not None:
            if not isinstance(fallback, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", fallback):
                raise ValueError("invalid local recovery name")
            recovered = python_details(real(root / "recovered" / fallback))
            if details["version"] != recovered["version"] or details["packages"] != recovered["packages"]:
                raise ValueError("recovery metadata differs from original")
            if not details["binary"] and recovered["binary"]:
                details = dict(recovered, recovery=fallback)
        status = "recovered" if "recovery" in details else "present" if details["binary"] else "broken"
    else:
        if fallback is not None:
            raise ValueError("unexpected recovery")
        details = node_details(env)
        status = ("present" if details["packages"] and not details["uninspected_links"]
                  else "unverified")
    inputs = manifests(env.parent, kind)
    fingerprint = hashlib.sha256(encode(details["packages"]).encode()).hexdigest()
    return dict(path=str(env), folder=str(env.parent), engine=kind, status=status,
                inputs=inputs, package_digest=fingerprint, count=len(details["packages"]),
                review=entry.get("review", False), **details)


def _head(w, identifier):
    return w.sql("SELECT rev,doc FROM versions WHERE id=? ORDER BY rev DESC LIMIT 1",
                 (identifier,)).fetchone()


def _store(w, doc):
    doc = normalize(doc)
    prev = _head(w, doc["id"])
    if prev:
        if LABEL not in json.loads(prev[1])["tags"]:
            raise ValueError("reserved environment identifier already in use")
        if prev[1] == encode(doc):
            return key(doc["id"], prev[0]), False
    return w._publish(doc, None, prev[0] if prev else 0, "local"), True


def _selection(w):
    head = _head(w, INDEX)
    if not head:
        return None, []
    doc = json.loads(head[1])
    if LABEL not in doc["tags"]:
        raise ValueError("unexpected environment index")
    return "runtimes-" + str(head[0]), [dict(w._version(e["ref"])[1]["attrs"], ref=e["ref"])
                                       for e in doc["links"]]


def register(w, entries, expected=None):
    """Freeze the whole reviewed list or nothing. Indexing never acknowledges drift implicitly."""
    if not isinstance(entries, list) or not entries:
        raise ValueError("expected a nonempty list of environment paths")
    rows = [inspect(w.root, x) for x in entries]
    if len({r["path"] for r in rows}) != len(rows):
        raise ValueError("duplicate environment")
    with w._transaction("runtime-index", INDEX):
        old, _ = _selection(w)
        links = []
        for r in sorted(rows, key=lambda x: x["path"]):
            identifier = "runtime-" + hashlib.sha256(r["path"].encode()).hexdigest()[:32]
            tags = [LABEL, r["engine"], r["status"]] + (["review"] if r["review"] else [])
            ref, _ = _store(w, dict(id=identifier, kinds=["environment"], tags=tags, attrs=r))
            links.append(dict(role="environment", ref=ref))
        root, changed = _store(w, dict(id=INDEX, kinds=["collection"], tags=[LABEL], links=links))
        if changed and old != expected:
            raise ValueError("review the full replacement and pass the current snapshot with --expect")
        snap = "runtimes-" + root.split("@")[1]
        if changed:
            w.sql("INSERT INTO snapshots VALUES(?,?)", (snap, encode(w._resolve(root))))
        return dict(snapshot=snap, count=len(rows), changed=changed)


def summary(row):
    return {k: v for k, v in row.items() if k not in ("inputs", "install_markers", "packages", "binary")}


def for_desk(w, projects):
    """Attach owner-only hints at display time, outside the frozen desk graph."""
    snap, rows = _selection(w)
    if not snap:
        return
    folders = {Path(x["folder"]).expanduser(): x for x in projects}
    for row in rows:
        for folder in Path(row["path"]).parents:
            if folder in folders:
                folders[folder].setdefault("environments", []).append(summary(row))
                folders[folder]["runtime_snapshot"] = snap
                break


def lookup(w, folder, selector=None):
    """Only match an exact registered project. Never guess a sibling's environment."""
    folder = real(Path(folder).expanduser().absolute().resolve(strict=True))
    with w._transaction("runtime-check", INDEX):
        snap, rows = _selection(w)
    result = []
    for r in rows:
        env = Path(r["path"])
        if folder != env.parent or (selector and selector != env.name):
            continue
        item = summary(r)
        entry = {"path": str(env), "review": r["review"]}
        if r.get("recovery"):
            entry["fallback"] = r["recovery"]
        try:
            live = inspect(w.root, entry)
            changed = sorted(k for k in live if live.get(k) != r.get(k))
            if changed:
                item.update(status="changed", changes=changed)
        except (OSError, ValueError, RuntimeError):
            item.update(status="unavailable")
        if item["status"] not in ("present", "recovered"):
            item.pop("interpreter", None)
        result.append(item)
    state = "unregistered"
    if result:
        state = "choose" if len(result) > 1 else result[0]["status"]
    if state == "choose":
        for item in result:
            item.pop("interpreter", None)
    return dict(snapshot=snap, status=state, environments=result)

"""Local owner view of explicitly supplied folders and skill roots.

Do not expose these commands, the local database, or their generated HTML to
untrusted agents. Source documents are never imported or executed.
"""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import tempfile

from .catalog import Workspace
from .model import digest, encode, key, name, normalize, parse


ROOT = "desk-index"
LABEL = "desk-index-v1"
MAX_SKILL_BYTES = 2 * 1024 * 1024
MARKERS = {"pyproject.toml", "package.json", "pom.xml", "build.gradle", "build.gradle.kts",
           "go.mod", "Cargo.toml", "requirements.txt", "CMakeLists.txt", ".nvmrc", ".python-version"}
LOCKS = {"uv.lock", "poetry.lock", "go.sum", "Pipfile.lock", "Cargo.lock", "package-lock.json",
         "yarn.lock", "pnpm-lock.yaml", "bun.lock", "gradle.lockfile"}


def short_id(kind, *fields):
    return kind + "-" + hashlib.sha256(encode(fields).encode()).hexdigest()[:24]


def below(path, roots):
    return any(root == path or root in path.parents for root in roots)


def display(path):
    return "~/" + str(path.relative_to(Path.home())) if Path.home() in path.parents else str(path)


def folder_id(path):
    info = path.stat()
    # macOS has a birth time, so a rename on the same volume can retain its identity.
    if hasattr(info, "st_birthtime"):
        return short_id("project", info.st_dev, info.st_ino, info.st_birthtime)
    return short_id("project", str(path))


def project(path, group, previously):
    labels, stamps = set(), []
    with os.scandir(path) as files:
        for f in files:
            if f.is_symlink():
                continue
            labels.add(f.name)
            if f.is_file(follow_symlinks=False) and not f.name.startswith("."):
                stamps.append(f.stat(follow_symlinks=False).st_mtime)
    git = path / ".git"
    if git.is_dir() and not git.is_symlink():
        log = git / "logs" / "HEAD"
        if not log.parent.is_symlink() and not log.is_symlink() and log.is_file():
            stamps.append(log.stat().st_mtime)
    signal = datetime.fromtimestamp(max(stamps)).date().isoformat() if stamps else ""
    if previously:
        previously = datetime.strptime(previously, "%Y-%m-%d").date().isoformat()
    attrs = dict(title=path.name, folder=display(path), group=group,
                 last_signal=max(signal, previously), manifests=sorted(labels & MARKERS),
                 locks=sorted(labels & LOCKS), git=".git" in labels,
                 linked_git=".git" in labels and git.is_file(),
                 local_env=sorted(labels & {".venv", "node_modules"}))
    return dict(id=folder_id(path), kinds=["project"], tags=[LABEL], attrs=attrs, links=[])


def read_skill(path):
    """Hash one regular entry without parsing or copying its instructions."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as f:
        start = os.fstat(f.fileno())
        if not stat.S_ISREG(start.st_mode) or start.st_size > MAX_SKILL_BYTES:
            raise ValueError("unsupported skill file")
        sha, size = digest(f, limit=MAX_SKILL_BYTES)
        end = os.fstat(f.fileno())
        if start.st_mtime_ns != end.st_mtime_ns or start.st_size != size or size > MAX_SKILL_BYTES:
            raise ValueError("unstable skill file")
    return sha


def skill_entries(roots, excluded, stats):
    # A symlink may only point to a real direct child in an explicitly named root.
    approved = {r.resolve(strict=True) for r in roots.values()}
    docs = {}
    for client, root in sorted(roots.items()):
        name(client)
        for entry in sorted(root.iterdir()):
            if entry.name.startswith("."):
                continue
            try:
                real = entry.resolve(strict=True)
                if (real.parent not in approved or real.name.startswith(".")
                        or below(real, excluded) or not real.is_dir()):
                    stats["skipped_skills"] += 1
                    continue
                md = real / "SKILL.md"
                if md.is_symlink() or not md.is_file():
                    stats["skipped_skills"] += 1
                    continue
                sid = short_id("skill", str(real))
                if sid not in docs:
                    docs[sid] = dict(id=sid, kinds=["skill"], tags=[LABEL], attrs=dict(
                        title=real.name, folder=display(real), sha256=read_skill(md), entries=[]))
                docs[sid]["attrs"]["entries"].append(dict(client=client, label=entry.name,
                                                          alias=entry.is_symlink()))
            except (OSError, ValueError, RuntimeError):
                stats["skipped_skills"] += 1
    return list(docs.values())


def scan(config):
    excluded = [Path(p).expanduser().resolve() for p in config.get("exclude", [])]
    stats = dict(excluded=0, unavailable=0, skipped_skills=0)
    selected = {}
    for item in config["projects"]:
        p = Path(item["path"]).expanduser().absolute()
        try:
            if below(p, excluded):
                stats["excluded"] += 1
                continue
            if p.is_symlink() or p.resolve(strict=True) != p or not p.is_dir():
                stats["unavailable"] += 1
                continue
            if p in selected:
                continue
            selected[p] = project(p, item.get("group", ""), item.get("last_signal", ""))
        except (OSError, RuntimeError):
            stats["unavailable"] += 1
    for path, child in selected.items():
        for parent in path.parents:
            if parent in selected:
                selected[parent]["links"].append({"role": "contains", "ref": child["id"]})
                break
    docs = []
    for path in sorted(selected, key=lambda p: (-len(p.parts), str(p))):
        doc = selected[path]
        doc["links"].sort(key=lambda edge: edge["ref"])
        docs.append(doc)
    roots = {k: Path(v).expanduser().absolute() for k, v in config.get("skill_roots", {}).items()}
    if any(r.is_symlink() or r.resolve(strict=True) != r or below(r, excluded) for r in roots.values()):
        raise ValueError("expected explicit real skill roots outside exclusions")
    docs.extend(skill_entries(roots, excluded, stats))
    return docs, stats


def _current(w, asset):
    return w.sql("SELECT rev,doc FROM versions WHERE id=? ORDER BY rev DESC LIMIT 1",
                 (asset,)).fetchone()


def _upsert(w, row):
    doc = normalize(row)
    existing = _current(w, doc["id"])
    if existing:
        if LABEL not in json.loads(existing[1])["tags"]:
            raise ValueError("unrelated asset already uses this identifier")
        if existing[1] == encode(doc):
            return key(doc["id"], existing[0]), False
    return w._publish(doc, None, existing[0] if existing else 0, "local"), True


def _save(w, members):
    links = [{"role": role, "ref": ref} for role, ref in sorted(members)]
    root, changed = _upsert(w, dict(id=ROOT, kinds=["collection"], tags=[LABEL], links=links))
    snap = "desk-" + str(parse(root)[1])
    if changed:
        w.sql("INSERT INTO snapshots VALUES(?,?)", (snap, encode(w._resolve(root))))
    return snap


def _members(w):
    head = _current(w, ROOT)
    if not head:
        return []
    doc = json.loads(head[1])
    if LABEL not in doc["tags"]:
        raise ValueError("reserved collection name in use")
    return [(link["role"], link["ref"]) for link in doc["links"]]


def refresh(w, config):
    docs, skipped = scan(config)
    if not docs:
        raise ValueError("empty scan, keeping previous selection")
    if len({d["id"] for d in docs}) != len(docs):
        raise ValueError("duplicate identity, review the configured folders")
    with w._transaction("desk-refresh", ROOT):
        previous = _members(w)
        old = {parse(ref)[0]: ref for role, ref in previous if role != "memory"}
        members = [(k, ref) for k, ref in previous if k == "memory"]
        changed = 0
        for row in docs:
            ref, updated = _upsert(w, row)
            members.append((row["kinds"][0], ref))
            changed += updated
        removed = old.keys() - {d["id"] for d in docs}
        snap = _save(w, members)
    return dict(snapshot=snap, registered_or_updated=changed, left_view=len(removed), **skipped)


class StaleView(ValueError):
    """The owner must reload before acknowledging changed evidence."""


def remember(w, data, expected=None):
    """Store a user-authored decision with the exact supporting revisions."""
    allowed = {"project", "claim", "next", "state", "skills", "evidence"}
    if not isinstance(data, dict) or data.keys() - allowed:
        raise ValueError("unexpected memory fields")
    claim = data.get("claim")
    if not isinstance(claim, str) or not claim.strip():
        raise ValueError("provide a claim")
    if any(not isinstance(data.get(f, ""), str) for f in ("state", "next")):
        raise ValueError("expected text")
    with w._transaction("desk-remember", ROOT):
        members = _members(w)
        if expected is not None and (not members or expected != "desk-" + str(_current(w, ROOT)[0])):
            raise StaleView("refresh your view and review the current revisions")
        current = {(role, parse(ref)[0]): ref for role, ref in members}
        links = []
        for role, ids in [("project", [data.get("project")]), ("skill", data.get("skills", []))]:
            if not isinstance(ids, list):
                raise ValueError("expected a list of identifiers")
            for identifier in ids:
                wanted = current.get((role, name(identifier)))
                if not wanted:
                    raise ValueError("pick a current " + role)
                links.append(dict(role=role, ref=wanted))
        evidence = data.get("evidence", [])
        if not isinstance(evidence, list):
            raise ValueError("expected evidence list")
        for exact in evidence:
            if not isinstance(exact, str) or parse(exact)[1] is None:
                raise ValueError("evidence needs an exact reference")
            links.append(dict(role="evidence", ref=w._version(exact)[0]))
        attrs = dict(claim=claim.strip(), next=data.get("next", ""), state=data.get("state", ""))
        asset = short_id("note", links, attrs)
        existing = _current(w, asset)
        if existing:
            attrs["recorded"] = json.loads(existing[1])["attrs"]["recorded"]
        else:
            attrs["recorded"] = datetime.now(timezone.utc).isoformat()
        ref, _ = _upsert(w, dict(id=asset, kinds=["memory"], tags=[LABEL],
                                 attrs=attrs, links=links))
        if ("memory", ref) not in members:
            members.append(("memory", ref))
        snap = _save(w, members)
    return {"snapshot": snap, "ref": ref}


def overview(w):
    with w._transaction("desk-view", ROOT):
        current = _members(w)
        if not current:
            raise ValueError("refresh the desk first")
        snapshot = "desk-" + str(_current(w, ROOT)[0])
        items = {}
        by_name, by_hash = defaultdict(set), defaultdict(set)
        for role, ref in current:
            _, doc, _, _ = w._version(ref)
            row = dict(doc["attrs"], id=doc["id"], kind=role, ref=ref, links=doc["links"])
            items[row["id"]] = row
            if role == "skill":
                by_name[row["title"].casefold()].add(row["sha256"])
                by_hash[row["sha256"]].add(row["id"])
        for row in items.values():
            if row["kind"] == "skill":
                row["divergent"] = len(by_name[row["title"].casefold()]) > 1
                row["copies"] = len(by_hash[row["sha256"]])
            if row["kind"] == "memory":
                row["review"] = [link["ref"] for link in row["links"]
                                 if link["role"] in ("project", "skill")
                                 and items.get(parse(link["ref"])[0], {}).get("ref") != link["ref"]]
        from .environments import for_desk
        for_desk(w, (x for x in items.values() if x["kind"] == "project"))
        return dict(snapshot=snapshot, items=list(items.values()))


def render(w, target):
    payload = overview(w)
    raw = encode(payload).replace("<", r"\u003c")
    template = Path(__file__).with_name("desk.html").read_text(encoding="utf-8")
    if target.exists() and not target.read_bytes().startswith(b"<!doctype html><!-- assetspace-desk -->"):
        raise ValueError("refusing to replace an unrelated page")
    with tempfile.NamedTemporaryFile(dir=target.parent, mode="w", encoding="utf-8", delete=False) as f:
        f.write(template.replace("/*DATA*/", raw))
    os.replace(f.name, target)
    return payload["snapshot"]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", default=".assetspace")
    p.add_argument("command", choices=["refresh", "remember", "list", "render", "serve"])
    p.add_argument("source", nargs="?", default="-", help="JSON file or stdin")
    args = p.parse_args(argv)
    try:
        with Workspace(args.root) as w:
            if args.command == "serve":
                from .local import serve
                serve(w)
                return 0
            if args.command in ("refresh", "remember"):
                data = json.loads(sys.stdin.read() if args.source == "-" else
                                  Path(args.source).read_text(encoding="utf-8"))
                result = (refresh if args.command == "refresh" else remember)(w, data)
            elif args.command == "list":
                result = overview(w)
            else:
                result = {"snapshot": render(w, w.root / "desk.html")}
            print(encode(result))
        return 0
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error) as error:
        print(encode({"error": str(error)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

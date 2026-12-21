"""The CLI is the workspace owner's administrative interface."""
import argparse
import csv
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

from . import Workspace
from .compute import plan, run
from .example import populate


def parser():
    p = argparse.ArgumentParser(description="Compose, freeze and replay asset graphs.")
    p.add_argument("--root", default=".assetspace", help="trusted workspace directory")
    p.add_argument("--mount", action="append", default=[], metavar="NAME=DIR")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("env-index", help="freeze an explicit reviewed list of runtime directories")
    s.add_argument("json_file", type=Path)
    s.add_argument("--expect", help="current runtime snapshot when replacing the inventory")
    s = sub.add_parser("env", help="compare one project with its registered environments")
    s.add_argument("folder", nargs="?", default=".")
    s.add_argument("--name", help="exact environment directory name")
    s = sub.add_parser("env-share", help="create a private, snapshot-pinned lookup policy")
    s.add_argument("snapshot")
    s.add_argument("label")
    selection = s.add_mutually_exclusive_group(required=True)
    selection.add_argument("--ref", action="append", default=[])
    selection.add_argument("--all", action="store_true")
    sub.add_parser("init", help="create an empty workspace in a new directory")
    demo = sub.add_parser("demo", help="run the synthetic example in a temporary workspace")
    demo.add_argument("--view", type=Path, help="save the example as a new offline HTML file")
    sub.add_parser("seed", help="create a persistent example in a new directory")
    sub.add_parser("audit", help="show recent owner and reader activity")
    s = sub.add_parser("schema", help="register immutable field rules")
    s.add_argument("index")
    s.add_argument("json_file", type=Path)
    s = sub.add_parser("put", help="create an asset or append a complete revision")
    s.add_argument("json_file", type=Path)
    s.add_argument("--file", type=Path)
    s.add_argument("--base", type=int, default=0)
    s.add_argument("--store", default="local")
    s = sub.add_parser("search", help="search current revisions")
    s.add_argument("--kind")
    s.add_argument("--tag")
    s = sub.add_parser("find", help="search a frozen selection with pagination")
    s.add_argument("snapshot")
    s.add_argument("--actor", default="owner")
    for option in ("kind", "tag", "text"):
        s.add_argument("--" + option, default="")
    s.add_argument("--limit", type=int, default=10)
    s.add_argument("--offset", type=int, default=0)
    s = sub.add_parser("resume", help="summarize one exact project in a frozen snapshot")
    s.add_argument("snapshot")
    s.add_argument("--project", default="", help="defaults to the snapshot root")
    s.add_argument("--actor", default="owner")
    s.add_argument("--limit", type=int, default=12)
    s.add_argument("--offset", type=int, default=0)
    s = sub.add_parser("freeze", help="record the resolved graph")
    s.add_argument("ref")
    s.add_argument("snapshot")
    s = sub.add_parser("replicate", help="copy to another mounted store and verify")
    s.add_argument("ref")
    s.add_argument("store")
    for action in ("grant", "revoke"):
        s = sub.add_parser(action)
        s.add_argument("actor")
        s.add_argument("--ref", action="append", default=[])
        s.add_argument("--snapshot", action="append", default=[])
    for action in ("replay", "compare", "read", "view"):
        s = sub.add_parser(action)
        s.add_argument("snapshot")
        s.add_argument("--actor", default="owner", help="simulate a reader as the owner")
        if action == "replay":
            s.add_argument("--metadata-only", action="store_true")
        if action == "read":
            s.add_argument("ref", help="exact revision, up to 1 MiB UTF-8")
        if action in ("compare", "view"):
            s.add_argument("other")
        if action == "view":
            s.add_argument("output", type=Path, help="new private HTML file with snapshot metadata")
    for action in ("plan", "sum"):
        s = sub.add_parser(action)
        s.add_argument("snapshot")
        s.add_argument("project")
        s.add_argument("role")
        s.add_argument("column")
        if action == "sum":
            s.add_argument("output", help="new asset ID for the result")
    s = sub.add_parser("serve", help="serve read-only MCP stdio tools")
    s.add_argument("actor")
    return p


def execute(w, args):
    cmd = args.cmd
    if cmd in ("env-index", "env"):
        from .environments import lookup, register
        if cmd == "env":
            return lookup(w, args.folder, args.name)
        return register(w, json.loads(args.json_file.read_text(encoding="utf-8")), args.expect)
    if cmd == "env-share":
        from .runtime_mcp import export
        return export(w, args.snapshot, args.label, refs=args.ref, all_entries=args.all)
    if cmd == "init":
        return {"created": True}
    if cmd == "seed":
        return populate(w)
    if cmd == "audit":
        return w.audit()
    if cmd == "put":
        return w.put(json.loads(args.json_file.read_text(encoding="utf-8")),
                     args.file, base=args.base, store=args.store)
    if cmd == "schema":
        w.schema(args.index, json.loads(args.json_file.read_text(encoding="utf-8")))
        return args.index
    if cmd == "search":
        return w.search({k: v for k, v in {"kind": args.kind, "tag": args.tag}.items() if v})
    if cmd == "find":
        return w.find(args.snapshot, actor=args.actor, kind=args.kind, tag=args.tag,
                      text=args.text, limit=args.limit, offset=args.offset)
    if cmd == "freeze":
        return w.freeze(args.ref, args.snapshot)
    if cmd == "replicate":
        return w.replicate(args.ref, args.store)
    if cmd in ("grant", "revoke"):
        if not args.ref and not args.snapshot:
            raise ValueError("select an exact revision or a snapshot")
        w.access(args.actor, refs=args.ref, snapshots=args.snapshot, allow=cmd == "grant")
        return {"action": cmd, "actor": args.actor}
    if cmd == "resume":
        from .resume import resume
        return resume(w, args.snapshot, args.project, actor=args.actor,
                      limit=args.limit, offset=args.offset)
    if cmd == "replay":
        return w.replay(args.snapshot, actor=args.actor, verify=not args.metadata_only)
    if cmd == "read":
        return w.read(args.snapshot, args.ref, actor=args.actor).decode("utf-8")
    if cmd == "compare":
        return w.compare(args.snapshot, args.other, actor=args.actor)
    if cmd == "view":
        from .viewer import export
        export(w, args.snapshot, args.other, args.output, args.actor)
        return {"created": str(args.output)}
    if cmd == "serve":
        from .server import serve
        return serve(w, args.actor)
    inputs = (w, args.snapshot, args.project, args.role, args.column)
    if cmd == "plan":
        return plan(*inputs)
    if cmd == "sum":
        return run(*inputs, args.output)
    raise ValueError("unknown command")


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.cmd == "demo":
            with tempfile.TemporaryDirectory() as tmp, Workspace(Path(tmp)/"demo", create=True) as w:
                result = populate(w)
                if args.view:
                    from .viewer import export
                    export(w, "before", "after", args.view,
                           example=[result["original"], result["refreshed"]])
        else:
            mounts = dict(spec.split("=", 1) for spec in args.mount)
            with Workspace(args.root, create=args.cmd in ("init", "seed"), mounts=mounts) as w:
                result = execute(w, args)
        if args.cmd != "serve":
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, KeyError, sqlite3.Error, csv.Error) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

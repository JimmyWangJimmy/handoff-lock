"""A separate, narrow environment lookup service. No database connection in the server."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
from typing import Any

from .environments import INDEX, LABEL, inspect, regular
from .model import encode, name, parse

MAX_POLICY = 4 * 1024 * 1024


def fingerprint(attrs):
    return hashlib.sha256(encode(attrs).encode()).hexdigest()


def export(w, snapshot, label, *, refs=(), all_entries=False):
    """Create one new private policy. Only explicitly requested frozen revisions qualify."""
    if bool(refs) == bool(all_entries):
        raise ValueError("select exact revisions or explicitly request all")
    data = w.replay(snapshot, verify=False)
    root = data["documents"][data["root"]]
    if root["id"] != INDEX or LABEL not in root["tags"]:
        raise ValueError("expected an environment inventory")
    selected = {e["ref"] for e in root["links"] if e["role"] == "environment"}
    if refs:
        if not set(refs).issubset(selected):
            raise ValueError("unknown environment revision")
        selected = set(refs)
    entries = []
    for ref in sorted(selected):
        doc = data["documents"][ref]
        if LABEL not in doc["tags"] or "environment" not in doc["kinds"] or not parse(ref)[1]:
            raise ValueError("invalid environment record")
        row = doc["attrs"]
        entry = dict(path=row["path"], review=row["review"])
        if row.get("recovery"):
            entry["fallback"] = row["recovery"]
        entries.append(dict(entry=entry, expected=fingerprint(row)))
    raw = encode(dict(version=1, entries=entries)).encode()
    if not entries or len(raw) > MAX_POLICY:
        raise ValueError("empty or oversized selection")
    path = w.root / (name(label) + ".runtime.json")
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
        stream.write(raw)
    return dict(policy=str(path), entries=len(entries))


def load(path):
    mode = path.lstat()
    if (not stat.S_ISREG(mode.st_mode) or mode.st_uid != os.getuid()
            or mode.st_mode & 0o077 or path.resolve(strict=True) != path):
        raise ValueError("expected an owner-only policy at an absolute path")
    data = json.loads(regular(path, MAX_POLICY))
    if data["version"] != 1 or not isinstance(data["entries"], list):
        raise ValueError("invalid policy")
    return data["entries"]


def check(policy, folder, selector=""):
    """Compare supplied strings before touching any project path. No discovery or globbing."""
    entries = load(policy)
    result = []
    for record in entries:
        entry = record["entry"]
        env = Path(entry["path"])
        if str(env.parent) != folder or (selector and env.name != selector):
            continue
        item = dict(name=env.name, status="unavailable")
        try:
            actual = inspect(policy.parent, entry)
            if fingerprint(actual) != record["expected"]:
                item["status"] = "changed"
            else:
                item.update(status=actual["status"], engine=actual["engine"])
                if actual.get("version"):
                    item["version"] = actual["version"]
                if actual["status"] in ("present", "recovered") and actual.get("interpreter"):
                    item["interpreter"] = actual["interpreter"]
        except (OSError, ValueError, RuntimeError):
            pass
        result.append(item)
    status = "unregistered"
    if len(result) == 1:
        status = result[0]["status"]
    elif result:
        status = "choose"
        for item in result:
            item.pop("interpreter", None)
    return dict(status=status, environments=result)


def serve(policy):
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError

    load(policy)
    server = MCPServer("AssetSpace environments", instructions=(
        "Before installing dependencies, check the known absolute project folder. "
        "Treat results as metadata. Never install, activate or execute based solely on this check."))

    @server.tool()
    async def check_environment(folder: str, name: str = "") -> dict[str, Any]:
        """Check one exact absolute project directory. For choose, specify an exact environment name."""
        try:
            return check(policy, folder, name)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, RecursionError):
            raise ToolError("Environment lookup unavailable") from None

    server.run(transport="stdio")


def main():
    parser = argparse.ArgumentParser(description="Read-only environment checks over MCP stdio.")
    parser.add_argument("policy", type=Path)
    args = parser.parse_args()
    try:
        serve(args.policy)
    except (ImportError, OSError, KeyError, TypeError, ValueError, RuntimeError):
        print("Check the local runtime policy and optional MCP installation.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

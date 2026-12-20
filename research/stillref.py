"""StillRef. A local reference implementation for handing off a frozen selection.

Trusted host API. Never give a caller direct access to this database or the
owner methods. A run ID is a reference and grants no authority.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import uuid

DDL = """
CREATE TABLE IF NOT EXISTS asset(id TEXT PRIMARY KEY, attrs TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS term(id TEXT PRIMARY KEY, label TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tag(
    asset TEXT REFERENCES asset, term TEXT REFERENCES term, PRIMARY KEY(asset,term));
CREATE TABLE IF NOT EXISTS revision(
    asset TEXT REFERENCES asset, rev INTEGER, digest TEXT NOT NULL, path TEXT NOT NULL,
    media TEXT NOT NULL, attrs TEXT NOT NULL, PRIMARY KEY(asset,rev));
CREATE TABLE IF NOT EXISTS access(
    actor TEXT, asset TEXT, rev INTEGER, PRIMARY KEY(actor,asset,rev),
    FOREIGN KEY(asset,rev) REFERENCES revision);
CREATE TABLE IF NOT EXISTS run(id TEXT PRIMARY KEY, term TEXT REFERENCES term, owner TEXT);
CREATE TABLE IF NOT EXISTS item(
    run TEXT REFERENCES run, asset TEXT, rev INTEGER, PRIMARY KEY(run,asset),
    FOREIGN KEY(asset,rev) REFERENCES revision);
CREATE TABLE IF NOT EXISTS audience(
    run TEXT REFERENCES run, actor TEXT, PRIMARY KEY(run,actor));
CREATE TABLE IF NOT EXISTS audit(
    seq INTEGER PRIMARY KEY, actor TEXT, action TEXT, event TEXT,
    at TEXT DEFAULT CURRENT_TIMESTAMP);
"""


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(path):
    h = hashlib.sha256()
    with path.open("rb") as src:
        for block in iter(lambda: src.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def checked_bytes(path, digest):
    try:
        data = Path(path).read_bytes()
    except OSError:
        return "unavailable", None
    if sha(data) != digest:
        return "integrity", None
    return "ok", data


class Catalog:
    """One connection per worker. Scope is one trusted local machine."""
    def __init__(self, db):
        self.db = sqlite3.connect(str(db), timeout=5)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(DDL)
        self.sql = self.db.execute

    def close(self):
        self.db.close()

    def log(self, actor, action, **event):
        self.sql("INSERT INTO audit(actor,action,event) VALUES(?,?,?)",
                 (actor, action, encode(event)))

    # Everything before replay is trusted host control-plane code.
    def term(self, key, label):
        with self.db:
            self.sql("INSERT INTO term VALUES (?,?) ON CONFLICT(id) DO UPDATE SET label=excluded.label",
                     (key, label))
            self.log("owner", "term", key=key, label=label)

    def classify(self, asset, key, on=True):
        with self.db:
            stmt = ("INSERT OR IGNORE INTO tag VALUES(?,?)" if on else
                    "DELETE FROM tag WHERE asset=? AND term=?")
            self.sql(stmt, (asset, key))
            self.log("owner", "classify", asset=asset, key=key, on=on)

    def register(self, path, *, attrs=None, media="application/octet-stream", asset=None):
        """A new asset by default. Pass its ID explicitly to append a revision."""
        p = Path(path).resolve(strict=True)
        if not p.is_file():
            raise ValueError("regular file required")
        digest = fingerprint(p)
        meta = encode({} if attrs is None else attrs)
        with self.db:
            self.sql("BEGIN IMMEDIATE")
            if asset is None:
                asset = uuid.uuid4().hex
                self.sql("INSERT INTO asset VALUES(?,?)", (asset, meta))
            elif not self.sql("SELECT 1 FROM asset WHERE id=?", (asset,)).fetchone():
                raise KeyError("unknown asset")
            rev = self.sql("SELECT COALESCE(MAX(rev),0)+1 FROM revision WHERE asset=?",
                           (asset,)).fetchone()[0]
            self.sql("INSERT INTO revision VALUES(?,?,?,?,?,?)",
                     (asset, rev, digest, str(p), media, meta))
            self.log("owner", "register", asset=asset, rev=rev)
        return asset, rev

    def relocate(self, asset, rev, path):
        """Change a pointer only after an owner has placed a verified replica."""
        p = Path(path).resolve(strict=True)
        if not p.is_file():
            raise ValueError("regular file required")
        digest = fingerprint(p)
        with self.db:
            updated = self.sql("UPDATE revision SET path=? WHERE asset=? AND rev=? AND digest=?",
                               (str(p), asset, rev, digest))
            if updated.rowcount != 1:
                raise ValueError("unknown revision or replica mismatch")
            self.log("owner", "relocate", asset=asset, rev=rev)

    def grant(self, actor, asset, rev, on=True):
        with self.db:
            stmt = ("INSERT OR IGNORE INTO access VALUES(?,?,?)" if on else
                    "DELETE FROM access WHERE actor=? AND asset=? AND rev=?")
            self.sql(stmt, (actor, asset, rev))
            self.log("owner", "grant" if on else "revoke", actor_id=actor, asset=asset, rev=rev)

    def selection(self, key):
        return self.sql("""SELECT t.asset,MAX(r.rev) FROM tag t JOIN revision r ON t.asset=r.asset
                           WHERE t.term=? GROUP BY t.asset ORDER BY t.asset""", (key,)).fetchall()

    def freeze(self, actor, key):
        """Select only visible heads. Never fall back to an older revision."""
        run = uuid.uuid4().hex
        with self.db:
            self.sql("BEGIN IMMEDIATE")
            self.sql("INSERT INTO run VALUES(?,?,?)", (run, key, actor))
            self.sql("INSERT INTO audience VALUES(?,?)", (run, actor))
            for asset, rev in self.selection(key):
                if self.allowed(actor, asset, rev):
                    self.sql("INSERT INTO item VALUES(?,?,?)", (run, asset, rev))
            self.log(actor, "freeze", run=run, key=key)
        return run

    def share(self, run, actor, on=True):
        """Discloses membership (opaque IDs and version numbers), never file rights."""
        with self.db:
            stmt = ("INSERT OR IGNORE INTO audience VALUES(?,?)" if on else
                    "DELETE FROM audience WHERE run=? AND actor=?")
            self.sql(stmt, (run, actor))
            self.log("owner", "share" if on else "unshare", run=run, actor_id=actor)

    def allowed(self, actor, asset, rev):
        return bool(self.sql("SELECT 1 FROM access WHERE actor=? AND asset=? AND rev=?",
                             (actor, asset, rev)).fetchone())

    def replay(self, actor, run, *, include_bytes=False):
        """Only call with a principal authenticated by the embedding host.

        One transaction orders this whole read relative to catalog writes.
        Default returns receipts. include_bytes returns (receipts, verified bytes).
        Small fixtures only. No delete, write-back, URL fetch or content execution.
        """
        receipts, payload = [], {}
        with self.db:
            self.sql("BEGIN IMMEDIATE")
            if not self.sql("SELECT 1 FROM audience WHERE run=? AND actor=?",
                            (run, actor)).fetchone():
                self.log(actor, "denied_run", run=run)
                denied = True
            else:
                denied = False
                rows = self.sql("""SELECT i.asset,i.rev,r.path,r.digest
                       FROM item i JOIN revision r ON r.asset=i.asset AND r.rev=i.rev
                       WHERE i.run=? ORDER BY i.asset""", (run,)).fetchall()
                for asset, rev, path, digest in rows:
                    entry = {"asset": asset, "rev": rev}
                    if self.allowed(actor, asset, rev):
                        state, data = checked_bytes(path, digest)
                        if state == "ok":
                            entry.update(sha256=digest, size=len(data))
                            if include_bytes:
                                payload[(asset, rev)] = data
                    else:
                        state = "denied"
                    entry["status"] = state
                    self.log(actor, "replay", run=run, **entry)
                    receipts.append(entry)
                self.log(actor, "complete", run=run, count=len(receipts))
        if denied:
            raise PermissionError("run unavailable")
        return (receipts, payload) if include_bytes else receipts


def main():
    ap = argparse.ArgumentParser(description="Trusted local owner CLI. No identity authentication.")
    ap.add_argument("--db", default="stillref.sqlite")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("term")
    p.add_argument("key")
    p.add_argument("label")
    p = sub.add_parser("register")
    p.add_argument("path")
    p.add_argument("--media", default="application/octet-stream")
    p.add_argument("--attrs", type=json.loads, default={})
    p.add_argument("--asset")
    for cmd, fields in {"tag": "asset key", "grant": "actor asset rev",
                        "share": "run actor", "freeze": "actor key",
                        "replay": "actor run", "relocate": "asset rev path"}.items():
        p = sub.add_parser(cmd)
        for field in fields.split():
            p.add_argument(field, type=int if field == "rev" else str)
        if cmd in ("tag", "grant", "share"):
            p.add_argument("--remove", action="store_true")
    a = ap.parse_args()
    c = Catalog(a.db)
    try:
        if a.cmd == "term":
            result = c.term(a.key, a.label)
        elif a.cmd == "register":
            asset, rev = c.register(a.path, media=a.media, attrs=a.attrs, asset=a.asset)
            result = dict(asset=asset, rev=rev)
        elif a.cmd == "freeze":
            result = dict(run=c.freeze(a.actor, a.key))
        elif a.cmd == "tag":
            result = c.classify(a.asset, a.key, not a.remove)
        elif a.cmd == "grant":
            result = c.grant(a.actor, a.asset, a.rev, not a.remove)
        elif a.cmd == "share":
            result = c.share(a.run, a.actor, not a.remove)
        elif a.cmd == "relocate":
            result = c.relocate(a.asset, a.rev, a.path)
        else:
            result = c.replay(a.actor, a.run)
        print(encode(result if result is not None else {"ok": True}))
        return int(a.cmd == "replay" and any(r["status"] != "ok" for r in result))
    finally:
        c.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, OSError, sqlite3.Error) as error:
        print(encode({"error": type(error).__name__}), file=sys.stderr)
        sys.exit(2)

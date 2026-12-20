"""Owner-managed catalog. Use one Workspace per worker in a trusted host."""
import io
import json
import os
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .model import (check_fields, digest, encode, key, matches, name, normalize,
                    parse, selection, validate_schema)

DDL = """
CREATE TABLE IF NOT EXISTS versions(
  id TEXT, rev INTEGER, doc TEXT NOT NULL, hash TEXT, size INTEGER,
  PRIMARY KEY(id,rev));
CREATE TABLE IF NOT EXISTS replicas(
  hash TEXT, store TEXT, PRIMARY KEY(hash,store));
CREATE TABLE IF NOT EXISTS schemas(
  id TEXT PRIMARY KEY, fields TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS grants(
  actor TEXT, ref TEXT, PRIMARY KEY(actor,ref));
CREATE TABLE IF NOT EXISTS snapshots(
  id TEXT PRIMARY KEY, graph TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audience(
  actor TEXT, snapshot TEXT, PRIMARY KEY(actor,snapshot));
CREATE TABLE IF NOT EXISTS events(
  seq INTEGER PRIMARY KEY, at TEXT DEFAULT CURRENT_TIMESTAMP,
  actor TEXT, action TEXT, target TEXT, outcome TEXT);
"""
HEADS = """SELECT v.id, v.rev, v.doc FROM versions v JOIN
 (SELECT id, MAX(rev) rev FROM versions GROUP BY id) h USING(id,rev) ORDER BY v.id"""


class Denied(PermissionError):
    def __init__(self):
        super().__init__("missing or unauthorized selection")


class Workspace:
    def __init__(self, folder, *, create=False, mounts=None):
        self.root = Path(folder).resolve()
        db = self.root / "catalog.sqlite"
        if create:
            self.root.mkdir(parents=True, exist_ok=False, mode=0o700)
        elif not db.is_file():
            raise ValueError("workspace missing")
        if create:
            db.touch(mode=0o600, exist_ok=False)
        self.db = sqlite3.connect(db, timeout=10, isolation_level=None)
        self.sql = self.db.execute
        self.stores = {"local": self.root / "objects"}
        for alias, path in (mounts or {}).items():
            if name(alias) == "local":
                raise ValueError("cannot remap local storage")
            self.stores[alias] = Path(path).resolve()
        if create:
            self.db.executescript(DDL + "PRAGMA user_version=1;")
        elif self.sql("PRAGMA user_version").fetchone()[0] != 1:
            self.db.close()
            raise ValueError("unknown catalog version")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.db.close()

    @contextmanager
    def _transaction(self, action, target, actor="owner"):
        self.sql("BEGIN IMMEDIATE")
        try:
            yield
            self._log(actor, action, target, "ok")
            self.db.commit()
        except BaseException as error:
            self.db.rollback()
            self._log(actor, action, target, "denied" if isinstance(error, Denied) else "error")
            raise

    def _log(self, actor, action, target, outcome):
        self.sql("INSERT INTO events(actor,action,target,outcome) VALUES(?,?,?,?)",
                 (actor, action, target, outcome))

    def audit(self, limit=50):
        fields = ("seq", "at", "actor", "action", "target", "outcome")
        return [dict(zip(fields, row)) for row in
                self.sql("SELECT * FROM events ORDER BY seq DESC LIMIT ?", (limit,))]

    def schema(self, index, fields):
        """Register an immutable, explicitly versioned field set, e.g. audio.v1."""
        name(index)
        validate_schema(fields)
        with self._transaction("schema", index):
            self.sql("INSERT INTO schemas VALUES(?,?)", (index, encode(fields)))

    def _store(self, source, alias, expected=None):
        folder = self.stores[alias]
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
            tmp_path = Path(tmp.name)
            try:
                info = digest(source, tmp)
                if expected is not None and info != expected:
                    raise ValueError("source integrity failure")
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp.close()
                target = folder / info[0]
                if target.exists():
                    with target.open("rb") as current:
                        if digest(current) != info:
                            raise ValueError("existing replica corrupt")
                else:
                    os.replace(tmp_path, target)
                self.sql("INSERT OR IGNORE INTO replicas VALUES(?,?)", (info[0], alias))
                return info
            finally:
                tmp_path.unlink(missing_ok=True)

    def _publish(self, doc, stream, base, store):
        asset = doc["id"]
        current = self.sql("SELECT COALESCE(MAX(rev),0) FROM versions WHERE id=?",
                           (asset,)).fetchone()[0]
        if type(base) is not int or base != current:
            raise ValueError("revision conflict, review the current asset first")
        for schema in doc["schemas"]:
            row = self.sql("SELECT fields FROM schemas WHERE id=?", (schema,)).fetchone()
            if not row:
                raise ValueError("unknown schema " + schema)
            check_fields(json.loads(row[0]), doc["attrs"])
        sha, size = self._store(stream, store) if stream is not None else (None, None)
        self.sql("INSERT INTO versions VALUES(?,?,?,?,?)",
                 (asset, current + 1, encode(doc), sha, size))
        ref = key(asset, current + 1)
        for link in doc["links"]:
            if "ref" in link:
                self._version(link["ref"])
        return ref

    def put(self, doc, file=None, *, base=0, store="local"):
        """Append a complete version. Omitting the file makes this version metadata only."""
        doc = normalize(doc)
        with self._transaction("put", doc["id"]):
            if file is None:
                return self._publish(doc, None, base, store)
            with Path(file).open("rb") as stream:
                return self._publish(doc, stream, base, store)

    def batch(self, docs):
        """Register new metadata records in dependency order, atomically."""
        result = []
        with self._transaction("batch", "metadata"):
            for doc in docs:
                result.append(self._publish(normalize(doc), None, 0, "local"))
            self._log("owner", "batch-size", str(len(result)), "ok")
        return result

    def _version(self, ref):
        asset, n = parse(ref)
        if n is None:
            row = self.sql("SELECT rev,doc,hash,size FROM versions WHERE id=? ORDER BY rev DESC LIMIT 1",
                           (asset,)).fetchone()
        else:
            row = self.sql("SELECT rev,doc,hash,size FROM versions WHERE id=? AND rev=?",
                           (asset, n)).fetchone()
        if not row:
            raise ValueError("unknown asset revision")
        return key(asset, row[0]), json.loads(row[1]), row[2], row[3]

    def _paths(self, sha):
        for (alias,) in self.sql("SELECT store FROM replicas WHERE hash=? ORDER BY store", (sha,)):
            if alias in self.stores:
                yield self.stores[alias] / sha

    def _verify(self, sha, size, output=None):
        if sha is None:
            raise ValueError("asset has no file")
        for path in self._paths(sha):
            try:
                with path.open("rb") as src:
                    if os.fstat(src.fileno()).st_size != size:
                        continue
                    if digest(src, output, limit=size) == (sha, size):
                        return path
            except OSError:
                pass
            if output is not None:
                output.seek(0)
                output.truncate()
        raise ValueError("no intact replica available")

    def replicate(self, ref, store):
        with self._transaction("replicate", ref):
            exact, _, sha, size = self._version(ref)
            with self._verify(sha, size).open("rb") as src:
                self._store(src, store, (sha, size))
            with (self.stores[store] / sha).open("rb") as dst:
                if digest(dst) != (sha, size):
                    raise ValueError("replica verification failed")
            return exact

    def _query(self, q):
        selection(q)
        return [key(asset, n) for asset, n, doc in self.sql(HEADS)
                if matches(json.loads(doc), q)]

    def search(self, query):
        with self._transaction("search", "catalog"):
            return self._query(query)

    def _resolve(self, root):
        """Retain cycles and shared nodes. Visit each exact revision once."""
        root = self._version(root)[0]
        # A single transaction gives every selector the same set of heads.
        heads, compiled = None, {}
        todo, nodes, edges = [root], {}, []
        while todo:
            ref = todo.pop()
            if ref in nodes:
                continue
            _, doc, sha, size = self._version(ref)
            nodes[ref] = {"sha256": sha, "size": size}
            for index, link in enumerate(doc["links"]):
                if "query" in link:
                    if heads is None:
                        heads = [(key(a, n), json.loads(d)) for a, n, d in self.sql(HEADS)]
                    q = link["query"]
                    signature = encode(q)
                    if signature not in compiled:
                        compiled[signature] = [k for k, d in heads if matches(d, q)]
                    targets = compiled[signature]
                else:
                    target = link["ref"]
                    targets = [self._version(target)[0]]
                for dest in targets:
                    edges.append([ref, index, link["role"], dest])
                    todo.append(dest)
        return {"format": 1, "root": root, "nodes": nodes, "edges": sorted(edges)}

    def freeze(self, root, snapshot):
        with self._transaction("freeze", name(snapshot)):
            graph = self._resolve(root)
            self.sql("INSERT INTO snapshots VALUES(?,?)", (snapshot, encode(graph)))
            return graph

    def _snapshot(self, snapshot):
        row = self.sql("SELECT graph FROM snapshots WHERE id=?", (snapshot,)).fetchone()
        if row is None:
            raise Denied()
        return json.loads(row[0])

    def access(self, actor, *, refs=(), snapshots=(), allow=True):
        """Explicit grants only. No project inheritance or grant to future revisions."""
        if name(actor) == "owner" or type(allow) is not bool:
            raise ValueError("expected an independent reader and an explicit grant or denial")
        with self._transaction("grant" if allow else "revoke", actor):
            for ref in refs:
                if parse(ref)[1] is None:
                    raise ValueError("grant a specific revision")
                exact = self._version(ref)[0]
                self.sql("INSERT OR IGNORE INTO grants VALUES(?,?)" if allow else
                         "DELETE FROM grants WHERE actor=? AND ref=?", (actor, exact))
                self._log("owner", "allow-ref" if allow else "deny-ref", exact, actor)
            for snap in snapshots:
                self._snapshot(snap)
                self.sql("INSERT OR IGNORE INTO audience VALUES(?,?)" if allow else
                         "DELETE FROM audience WHERE actor=? AND snapshot=?", (actor, snap))
                self._log("owner", "allow-snapshot" if allow else "deny-snapshot", snap, actor)

    def _authorized(self, snapshot, actor):
        if actor != "owner" and not self.sql(
                "SELECT 1 FROM audience WHERE actor=? AND snapshot=?", (actor, snapshot)).fetchone():
            raise Denied()
        graph = self._snapshot(snapshot)
        if actor != "owner":
            allowed = {r[0] for r in self.sql("SELECT ref FROM grants WHERE actor=?", (actor,))}
            if not allowed.issuperset(graph["nodes"]):
                raise Denied()
        return graph

    def replay(self, snapshot, *, actor="owner", verify=True):
        with self._transaction("replay", name(snapshot), name(actor)):
            graph = self._authorized(snapshot, actor)
            docs, schemas, checked = {}, {}, set()
            for ref, blob in graph["nodes"].items():
                _, doc, sha, size = self._version(ref)
                if blob != {"sha256": sha, "size": size}:
                    raise ValueError("snapshot disagrees with catalog")
                if verify and sha is not None and sha not in checked:
                    self._verify(sha, size)
                    checked.add(sha)
                docs[ref] = doc
                for index in doc["schemas"]:
                    schemas[index] = json.loads(self.sql(
                        "SELECT fields FROM schemas WHERE id=?", (index,)).fetchone()[0])
            return dict(graph, documents=docs, schemas=schemas, verified=verify)

    def find(self, snapshot, *, actor="owner", kind="", tag="", text="", limit=10, offset=0):
        """Page through authorized metadata. Never use present-day heads for this."""
        if type(limit) is not int or not 1 <= limit <= 50 or type(offset) is not int or offset < 0:
            raise ValueError("invalid page")
        query = {k: v for k, v in (("kind", kind), ("tag", tag)) if v}
        with self._transaction("find", name(snapshot), name(actor)):
            graph = self._authorized(snapshot, actor)
            rows, count = [], 0
            for ref in sorted(graph["nodes"]):
                _, doc, _, _ = self._version(ref)
                if not matches(doc, query) or (text and text.casefold() not in encode(doc).casefold()):
                    continue
                if offset <= count < offset + limit:
                    rows.append(dict(ref=ref, kinds=doc["kinds"], tags=doc["tags"],
                                     attrs=doc["attrs"]))
                count += 1
            return {"total": count, "offset": offset, "items": rows}

    def read(self, snapshot, ref, *, actor="owner", limit=1024 * 1024):
        with self._transaction("read", name(snapshot), name(actor)):
            graph = self._authorized(snapshot, actor)
            if ref not in graph["nodes"]:
                raise Denied()
            blob = graph["nodes"][ref]
            if (blob["size"] or 0) > limit:
                raise ValueError("file exceeds read limit")
            buffer = io.BytesIO()
            self._verify(blob["sha256"], blob["size"], buffer)
            return buffer.getvalue()

    def compare(self, before, after, *, actor="owner"):
        with self._transaction("compare", name(before), name(actor)):
            a = self._authorized(before, actor)
            b = self._authorized(name(after), actor)
            removed = a["nodes"].keys() - b["nodes"].keys()
            added = b["nodes"].keys() - a["nodes"].keys()
            old = set(map(tuple, a["edges"]))
            new = set(map(tuple, b["edges"]))
            changed = {e[0] for e in old ^ new}
            impacted = changed | removed | added
            parents = {}
            for src, _, _, dest in old | new:
                parents.setdefault(dest, set()).add(src)
            todo = list(impacted)
            while todo:
                for parent in parents.get(todo.pop(), ()):
                    if parent not in impacted:
                        impacted.add(parent)
                        todo.append(parent)
            return dict(removed=sorted(removed), added=sorted(added),
                        detached=sorted(old-new), attached=sorted(new-old),
                        review=sorted(impacted - removed - added))

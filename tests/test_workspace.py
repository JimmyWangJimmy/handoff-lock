import json
import shutil
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from assetspace import Denied, Workspace
from assetspace.compute import plan, run
from assetspace.example import populate
from assetspace.viewer import export


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.volume = self.root / "volume"
        self.w = Workspace(self.root / "db", create=True, mounts={"mirror": self.volume})
        self.addCleanup(self.w.db.close)
        self.file = self.root / "source"

    def test_reuse_with_multiple_roles_and_versions(self):
        results = populate(self.w)
        self.assertEqual(results["original"]["sum"], 12)
        self.assertEqual(results["refreshed"]["sum"], 28)
        self.assertEqual(results["changes"]["review"], ["brief@1", "survey@1"])
        graph = self.w.replay("after")
        self.assertIn(["audit@1", 0, "evidence", "april@1"], graph["edges"])
        self.assertIn(["survey@1", 0, "input", "april@2"], graph["edges"])
        self.assertIn("april@1", graph["nodes"])
        self.assertEqual(len(list((self.w.root/"objects").iterdir())), 5)
        outputs = self.w.replay("results")
        self.assertIn("comparison@1", outputs["documents"])
        self.assertEqual(json.loads(self.w.read("results", "original-total@1"))["sum"], 12)
        self.assertEqual(self.w.search({"kind": "project"}), ["audit@1", "brief@1",
                                                            "comparison@1", "survey@1"])

    def test_same_payload_different_identities_and_access(self):
        self.file.write_bytes(b"\x00\xff")
        for asset in ("a", "b"):
            self.w.put({"id": asset}, self.file)
            self.w.freeze(asset, asset)
        self.assertEqual(len(list((self.w.root/"objects").iterdir())), 1)
        self.w.access("reader", refs=["a@1"], snapshots=["a", "b"])
        self.assertEqual(self.w.read("a", "a@1", actor="reader"), self.file.read_bytes())
        with self.assertRaises(Denied):
            self.w.read("b", "b@1", actor="reader")
        with self.assertRaises(Denied):
            self.w.read("a", "b@1", actor="reader")

    def test_no_inherited_or_future_access(self):
        populate(self.w)
        self.w.access("reviewer", snapshots=["after"])
        with self.assertRaises(Denied):
            self.w.compare("before", "after", actor="reviewer")
        self.w.access("reviewer", refs=["april@2", "may@1"])
        self.w.replay("after", actor="reviewer")
        self.w.access("reviewer", refs=["april@1"], allow=False)
        for snapshot in ("before", "after"):
            with self.assertRaises(Denied):
                self.w.replay(snapshot, actor="reviewer", verify=False)
        self.assertEqual(self.w.audit(1)[0]["outcome"], "denied")
        with self.assertRaises(ValueError):
            self.w.access("reviewer", refs=["april"])

    def test_query_membership_is_frozen(self):
        self.w.put({"id": "team", "links": [{"role": "read", "query": {"tag": "today"}}]})
        self.w.freeze("team", "empty")
        self.w.put({"id": "text", "tags": ["today"]})
        self.w.freeze("team@1", "one")
        self.w.put({"id": "text", "tags": ["past"]}, base=1)
        self.w.freeze("team@1", "empty-again")
        self.assertEqual(self.w.compare("empty", "one")["added"], ["text@1"])
        self.assertEqual(self.w.compare("one", "empty-again")["removed"], ["text@1"])
        self.assertEqual(self.w.compare("empty", "empty-again")["review"], [])
        self.assertIn("text@1", self.w.replay("one")["nodes"])
        with self.assertRaises(sqlite3.IntegrityError):
            self.w.freeze("team", "one")

    def test_schema_evolution_and_unknown_media(self):
        self.w.schema("media.v1", {"length": {"type": "number", "min": 0, "unit": "s",
                                             "required": True}})
        self.w.schema("media.v2", {"ticks": {"type": "integer", "required": True}})
        attrs = {"length": 1.5, "extensions": {"new": ["原文", 2]}}
        self.w.put({"id": "样本", "schemas": ["media.v1"], "attrs": attrs,
                    "kinds": ["new-type", "text"]})
        self.w.put({"id": "样本", "schemas": ["media.v2"], "attrs": {"ticks": 3}}, base=1)
        self.w.freeze("样本@1", "old")
        self.assertEqual(self.w.replay("old")["documents"]["样本@1"]["attrs"], attrs)
        with self.assertRaises(sqlite3.IntegrityError):
            self.w.schema("media.v1", {"new": {"type": "string"}})
        for bad in (-1, True, None, "bad"):
            with self.assertRaises(ValueError):
                self.w.put({"id": "bad", "schemas": ["media.v1"], "attrs": {"length": bad}})

    def test_incomplete_updates_are_not_silent(self):
        self.w.put({"id": "asset"})
        with self.assertRaises(ValueError):
            self.w.put({"id": "asset", "links": [{"role": "next", "ref": "missing"}]}, base=1)
        self.assertEqual(self.w.put({"id": "asset"}, base=1), "asset@2")
        with Workspace(self.w.root) as another, self.assertRaises(ValueError):
            another.put({"id": "asset"}, base=1)

    def test_cyclic_graph_with_shared_leaf(self):
        self.w.put({"id": "x"})
        self.w.put({"id": "a", "links": [{"role": "self", "ref": "a"},
                                          {"role": "file", "ref": "x"}]})
        self.w.put({"id": "b", "links": [{"role": "also", "ref": "a"},
                                          {"role": "file", "ref": "x"}]})
        self.w.put({"id": "a", "links": [{"role": "back", "ref": "b"},
                                          {"role": "file", "ref": "x"}]}, base=1)
        current = self.w.freeze("a", "loop")
        self.assertEqual(len(current["nodes"]), 3)
        self.assertEqual(len(current["edges"]), 4)
        self.w.put({"id": "x"}, base=1)
        self.w.freeze("a", "changed")
        self.assertEqual(self.w.compare("loop", "changed")["review"], ["a@2", "b@1"])

    def test_storage_move_and_corruption(self):
        self.file.write_bytes(b"original")
        self.w.put({"id": "blob"}, self.file)
        self.w.freeze("blob", "now")
        self.w.replicate("blob@1", "mirror")
        self.file.unlink()
        next((self.w.root/"objects").iterdir()).write_bytes(b"modified")
        self.assertEqual(self.w.read("now", "blob@1"), b"original")
        next(self.volume.iterdir()).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.w.replay("now")
        self.assertFalse(self.w.replay("now", verify=False)["verified"])

    def test_copy_workspace_and_replay_in_another_process(self):
        populate(self.w)
        dest = self.root / "other"
        shutil.copytree(self.w.root, dest)
        result = subprocess.run([sys.executable, "-m", "assetspace", "--root", str(dest),
                                 "read", "before", "april@1", "--actor", "reviewer"],
                                capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout), "count\n12\n")

    def test_compute_plan_and_role_boundaries(self):
        populate(self.w)
        p = plan(self.w, "after", "survey@1", "input", "count")
        self.assertEqual(p["inputs"], ["april@2", "may@1"])
        self.assertFalse(p["network"])
        with self.assertRaises(ValueError):
            run(self.w, "after", "survey@1", "input", "absent", "bad")
        self.assertNotIn("bad@1", self.w.search({"kind": "artifact"}))
        with self.assertRaises(ValueError):
            self.w.read("after", "april@2", limit=2)

    def test_offline_view_escapes_metadata_and_refuses_overwrite(self):
        unsafe = "</script><script>alert('x')</script>"
        self.w.put({"id": "text", "attrs": {"title": unsafe}})
        self.w.freeze("text", "x")
        page = self.root/"local.html"
        export(self.w, "x", "x", page)
        self.assertNotIn(unsafe, page.read_text(encoding="utf-8"))
        with self.assertRaises(FileExistsError):
            export(self.w, "x", "x", page)
        with self.assertRaises(Denied):
            export(self.w, "x", "x", self.root / "forbidden.html", actor="agent")
        self.assertFalse((self.root / "forbidden.html").exists())

    def test_unsafe_schema_and_link_rejected(self):
        for doc in [{"id": "../no"}, {"id": "x", "schemas": ["unknown"]},
                    {"id": "x", "links": [{"ref": "a", "role": "b", "query": {}}]},
                    {"id": "x", "links": [{"query": {"sql": "no"}, "role": "b"}]}]:
            with self.assertRaises(ValueError):
                self.w.put(doc)
        self.assertEqual(self.w.search({"kind": "x"}), [])

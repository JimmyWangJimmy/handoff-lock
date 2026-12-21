import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from assetspace import Workspace
from assetspace.catalog import Denied
from assetspace.example import populate
from assetspace.resume import resume


class ResumeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.w = Workspace(Path(tmp.name) / "work", create=True)
        self.addCleanup(self.w.db.close)
        populate(self.w)

    def test_pinned_scope_and_paging(self):
        with patch.object(self.w, "_verify", side_effect=AssertionError):
            original = resume(self.w, "before", "survey@1", actor="reviewer")
            self.assertEqual({r["ref"] for r in original["items"]}, {"sum@1", "april@1"})
            self.assertEqual(original["stored_bytes"], len(b"count\n12\n"))
            after = resume(self.w, "after")
            self.assertEqual(after["multi_revision_assets"], 1)
            self.assertEqual(after["by_kind"]["table"], 3)
            self.assertEqual(after["items"][0]["ref"], "observation@1")
            pages = []
            offset = 0
            while offset is not None:
                page = resume(self.w, "after", limit=2, offset=offset)
                pages.extend(page["items"])
                offset = page["next_offset"]
            self.assertEqual(pages, after["items"])
        with self.assertRaises(Denied):
            resume(self.w, "after", actor="reviewer")
        for args in [dict(project="survey"), dict(project="sum@1"), dict(project="audit@7"),
                     dict(limit=51), dict(limit=True), dict(offset=-1)]:
            with self.assertRaises(ValueError):
                resume(self.w, "after", **args)

    def test_exact_reverse_notes_cycles_and_open_kinds(self):
        def put(asset, kind, pairs=(), base=0, **attrs):
            return self.w.put(dict(id=asset, kinds=[kind], attrs=attrs,
                                   links=[dict(role=r, ref=x) for r, x in pairs]), base=base)
        put("lab", "project")
        put("probe", "custom-sensor", [("used-by", "lab")])
        put("lab", "project", [("model", "probe@1")], base=1, folder="/omit-me")
        put("old", "memory", [("project", "lab@1")], claim="outdated")
        put("new", "memory", [("project", "lab@2"), ("evidence", "probe@1")], claim="x"*600)
        put("desk", "collection", [("item", n) for n in ("lab", "old", "new")])
        self.w.freeze("desk", "my-desk")
        result = resume(self.w, "my-desk", "lab@2")
        self.assertEqual(result["by_kind"], {"custom-sensor": 1, "memory": 1})
        note = result["items"][0]
        self.assertEqual(note["via"]["direction"], "in")
        self.assertEqual(len(note["fields"]["claim"]), 400)
        self.assertNotIn("outdated", json.dumps(result))
        self.assertNotIn("omit-me", json.dumps(result))

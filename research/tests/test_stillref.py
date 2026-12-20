import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from stillref import Catalog
from experiment import history, CHANGES, PASS, ARMS


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = self.root / "catalog.sqlite"
        self.c = Catalog(self.db)
        self.addCleanup(self.c.close)
        self.f = self.root / "one"
        self.f.write_bytes(b"first")
        self.c.term("x", "Old label")
        self.a, self.v = self.c.register(self.f, attrs={"任意": [1, 2]}, media="x/new-format")
        self.c.classify(self.a, "x")
        self.c.grant("one", self.a, 1)
        self.r = self.c.freeze("one", "x")

    def test_new_vocabulary_and_label_change(self):
        self.c.term("x", "改名")
        self.c.term("y", "unexpected modality")
        self.c.classify(self.a, "y")
        self.c.classify(self.a, "x", False)
        self.assertEqual(self.c.selection("x"), [])
        self.assertEqual(self.c.selection("y"), [(self.a, 1)])
        self.assertEqual(self.c.replay("one", self.r)[0]["status"], "ok")

    def test_run_reference_alone_grants_nothing(self):
        self.c.grant("two", self.a, 1)
        with self.assertRaises(PermissionError):
            self.c.replay("two", self.r)
        self.assertEqual(self.c.sql("SELECT action FROM audit ORDER BY seq DESC LIMIT 1").fetchone()[0], "denied_run")

    def test_share_discloses_no_file_rights(self):
        self.c.share(self.r, "two")
        with patch("stillref.checked_bytes", side_effect=AssertionError("should never read")):
            receipts, content = self.c.replay("two", self.r, include_bytes=True)
        self.assertEqual(content, {})
        self.assertEqual(receipts, [{"asset": self.a, "rev": 1, "status": "denied"}])

    def test_unshare(self):
        self.c.share(self.r, "one", False)
        with self.assertRaises(PermissionError):
            self.c.replay("one", self.r)

    def test_duplicate_bytes_distinct_rights(self):
        other, _ = self.c.register(self.f)
        self.assertNotEqual(self.a, other)
        self.c.classify(other, "x")
        self.assertFalse(self.c.allowed("one", other, 1))
        self.assertEqual(len(self.c.replay("one", self.c.freeze("one", "x"))), 1)

    def test_move_then_reuse_path(self):
        new = self.root / "new"
        self.f.rename(new)
        self.c.relocate(self.a, 1, new)
        self.f.write_bytes(b"other")
        receipts, data = self.c.replay("one", self.r, include_bytes=True)
        self.assertEqual(data[(self.a, 1)], b"first")
        self.assertNotIn(str(self.root), json.dumps(receipts))

    def test_reject_bad_replica(self):
        wrong = self.root / "wrong"
        wrong.write_bytes(b"incorrect")
        with self.assertRaises(ValueError):
            self.c.relocate(self.a, self.v, wrong)
        self.assertEqual(self.c.replay("one", self.r)[0]["status"], "ok")

    def test_missing_data(self):
        self.f.unlink()
        self.assertEqual(self.c.replay("one", self.r)[0]["status"], "unavailable")

    def test_in_place_change(self):
        self.f.write_bytes(b"version two")
        self.c.register(self.f, asset=self.a)
        receipt, content = self.c.replay("one", self.r, include_bytes=True)
        self.assertEqual(receipt[0]["status"], "integrity")
        self.assertEqual(content, {})

    def test_no_grant_inheritance_or_fallback(self):
        self.c.register(self.f, asset=self.a)
        self.assertFalse(self.c.allowed("one", self.a, 2))
        self.assertEqual(self.c.replay("one", self.c.freeze("one", "x")), [])
        self.assertEqual(self.c.replay("one", self.r)[0]["rev"], 1)

    def test_simultaneous_changes_on_same_asset(self):
        other = Catalog(self.db)
        self.addCleanup(other.close)
        self.c.classify(self.a, "x", False)
        self.c.register(self.f, asset=self.a)
        self.c.grant("one", self.a, 2)
        new = self.root / "moved"
        self.f.rename(new)
        self.c.relocate(self.a, 1, new)
        self.c.grant("one", self.a, 1, False)
        new.write_bytes(b"changed")
        # Revocation takes precedence even over damaged content.
        self.assertEqual(other.replay("one", self.r)[0]["status"], "denied")
        self.c.grant("one", self.a, 1)
        self.assertEqual(other.replay("one", self.r)[0]["status"], "integrity")

    def test_rollback(self):
        before = self.c.sql("SELECT count(*) FROM run").fetchone()
        with self.assertRaises(sqlite3.IntegrityError):
            self.c.freeze("one", "not registered")
        self.assertEqual(before, self.c.sql("SELECT count(*) FROM run").fetchone())

    def test_duplicate_grant_is_idempotent(self):
        self.c.grant("one", self.a, 1)
        self.assertEqual(self.c.sql("SELECT count(*) FROM access").fetchone()[0], 1)

    def test_label_is_data(self):
        self.c.term("'; DROP TABLE asset;--", "from unknown input")
        self.assertEqual(len(self.c.selection("x")), 1)

    def test_all_events(self):
        actual = history(self.root, CHANGES)
        self.assertEqual(actual["pin"], ["ok","ok","ok","denied","integrity","absent"])
        self.assertEqual(actual["cached"][3], "stale_grant")

    def test_no_events(self):
        outcomes = history(self.root, [])
        self.assertTrue(all(set(outcomes[a]) <= PASS for a in ARMS))

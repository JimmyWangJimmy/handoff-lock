import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import handoff as hl


class LockTests(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.lock = self.root / hl.LOCK
        self.f = self.root / "a.csv"
        self.f.write_bytes(b"id\n12\n")
        (self.root / "b").write_bytes(bytes(range(256)))
        hl.pin(self.root, "parse", ["a.csv"])
        hl.pin(self.root, "graph", ["b"], ["parse"])
        hl.pin(self.root, "report", [], ["graph"])
        hl.pin(self.root, "unrelated", ["b"])

    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-B", hl.__file__, *args],
                              cwd=self.root, capture_output=True, text=True)

    def check(self, targets=None):
        return hl.evaluate(self.root, hl.load(self.root), targets)

    def test_relocatable(self):
        with TemporaryDirectory() as dest:
            new = Path(dest) / "copy"
            shutil.copytree(self.root, new)
            self.assertEqual(hl.evaluate(new, hl.load(new))["status"], "ok")
        self.assertNotIn(str(self.root), self.lock.read_text())
        self.assertNotIn("id\\n12", self.lock.read_text())

    def test_drift_same_time_and_length(self):
        old = self.f.stat()
        self.f.write_bytes(b"id\n21\n")
        os.utime(self.f, ns=(old.st_atime_ns, old.st_mtime_ns))
        rows = self.check()["tasks"]
        self.assertEqual(rows["parse"]["inputs"], [{"path": "a.csv", "reason":"changed"}])
        self.assertEqual(rows["report"]["blocked_by"], ["graph"])
        self.assertEqual(rows["graph"]["status"], "blocked")
        self.assertEqual(rows["unrelated"]["status"], "ok")

    def test_touch_or_unlisted_edit_is_irrelevant(self):
        os.utime(self.f, (1, 1))
        (self.root / "later").write_text("irrelevant")
        self.assertEqual(self.check()["status"], "ok")

    def test_scoped_check(self):
        self.f.unlink()
        self.assertEqual(self.check(["unrelated"])["status"], "ok")
        self.assertEqual(set(self.check(["graph"])["tasks"]), {"parse","graph"})
        self.assertEqual(self.check()["tasks"]["parse"]["inputs"][0]["reason"], "missing")

    def test_review_chain(self):
        self.f.write_bytes(b"new")
        with self.assertRaises(ValueError):
            hl.pin(self.root, "graph", ["b"], ["parse"], True)
        hl.pin(self.root, "parse", ["a.csv"], replace=True)
        self.assertEqual(self.check()["tasks"]["graph"]["repinned"], ["parse"])
        self.assertEqual(self.check()["tasks"]["report"]["status"], "blocked")
        hl.pin(self.root, "graph", ["b"], ["parse"], True)
        self.assertEqual(self.check()["tasks"]["report"]["status"], "stale")
        hl.pin(self.root, "report", [], ["graph"], True)
        self.assertEqual(self.check()["status"], "ok")

    def test_dedup_read(self):
        with patch.object(hl, "fingerprint", wraps=hl.fingerprint) as f:
            self.assertEqual(self.check()["checked_files"], 2)
            self.assertEqual(f.call_count, 2)

    def test_cycle_and_unknown(self):
        before = self.lock.read_bytes()
        for label in ("what","report","parse"):
            with self.assertRaises(ValueError):
                hl.pin(self.root, "parse", ["a.csv"], [label], True)
            self.assertEqual(before, self.lock.read_bytes())

    def test_invalid_paths(self):
        for p in ("../a", "./a", "/etc/hosts", "dir//file", "C:\\data", ".git/config",
                  "handoff.lock", "handoff.lock.writing", "foo\nbar", "abc/..", "AUX.txt"):
            with self.subTest(path=p), self.assertRaises(ValueError):
                hl.relative(p)

    def test_bad_lock(self):
        for raw in ('{}','{"version":1,"tasks":{}}','{"version":1,"version":1}',
                    '{"version":1,"tasks":{"x":{"inputs":{"../bad":"1"},"after":{}}}}',
                    '{"version":2,"tasks":{}}', 'invalid'):
            self.lock.write_text(raw)
            with self.assertRaises(ValueError):
                hl.load(self.root)

    def test_writer_conflict_and_rollback(self):
        before = self.lock.read_bytes()
        with hl.writer(self.root) as s:
            s.write(before)
            with self.assertRaises(ValueError):
                hl.pin(self.root, "etc", ["b"])
        with self.assertRaises(ValueError):
            hl.pin(self.root, "etc", ["absent"])
        self.assertEqual(self.lock.read_bytes(), before)
        self.assertFalse((self.root / (hl.LOCK+".writing")).exists())

    def test_symlink(self):
        self.f.unlink()
        try:
            self.f.symlink_to(self.root / "b")
        except OSError:
            self.skipTest("cannot create symlinks")
        self.assertEqual(self.check()["tasks"]["parse"]["inputs"][0]["reason"], "unreadable")
        with self.assertRaises(ValueError):
            hl.pin(self.root, "via_link", ["a.csv"])

    def test_directory_and_empty(self):
        (self.root / "dir").mkdir()
        for inputs in ([],["dir"]):
            with self.assertRaises(ValueError):
                hl.pin(self.root, "x", inputs)

    def test_pin_is_deterministic(self):
        original = self.lock.read_bytes()
        hl.pin(self.root, "parse", ["a.csv","a.csv"], replace=True)
        self.assertEqual(original, self.lock.read_bytes())

    def test_cli(self):
        self.assertEqual(self.run_cli("check").returncode, 0)
        self.assertEqual(self.run_cli("pin","parse","b").returncode, 2)
        self.f.unlink()
        r = self.run_cli("check","report","--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["status"], "review")
        self.assertEqual(self.run_cli("check","none").returncode, 2)
        self.assertEqual(self.run_cli("demo").returncode, 0)

    def test_unicode(self):
        (self.root / "一段 音频.wav").write_bytes(b"synthetic")
        hl.pin(self.root, "audio", ["一段 音频.wav"])
        self.assertEqual(self.check()["status"], "ok")

    def test_diamond(self):
        hl.pin(self.root, "overview", [], ["parse", "report", "unrelated"])
        self.assertEqual(len(self.check(["overview"])["tasks"]), 5)

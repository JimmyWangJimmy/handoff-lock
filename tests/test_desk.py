from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest

from assetspace import Workspace, Denied
from assetspace.desk import refresh, scan, overview, remember, render, StaleView
from assetspace.local import DeskServer


class DeskTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.w = Workspace(self.base / "db", create=True)
        self.addCleanup(self.w.db.close)
        self.project = self.base / "test"
        self.project.mkdir()
        self.skills = self.base / "skills"
        self.md = self.skills / "index" / "SKILL.md"
        self.md.parent.mkdir(parents=True)
        self.md.write_text("private instructions")
        self.cfg = {"projects": [{"path": str(self.project)}],
                    "skill_roots": {"client": str(self.skills)}}

    def make_note(self):
        listing = overview(self.w)
        return {"project": next(x["id"] for x in listing["items"] if x["kind"] == "project"),
                "skills": [x["id"] for x in listing["items"] if x["kind"] == "skill"],
                "claim": "reviewed", "state": "parked", "next": "verify the input"}

    def test_identity_and_aliases(self):
        other = self.base / "second"
        other.mkdir()
        (other / "share").symlink_to(self.md.parent, target_is_directory=True)
        (self.skills / "unsafe").symlink_to(self.project, target_is_directory=True)
        (self.project / "SKILL.md").write_text("outside")
        (self.md.parent / "extra").mkdir()
        (self.md.parent / "extra" / "SKILL.md").write_text("nested")
        self.cfg["skill_roots"]["second"] = str(other)
        self.cfg["projects"] *= 2
        docs, stats = scan(self.cfg)
        self.assertEqual(len(docs), 2)
        self.assertEqual(len(docs[-1]["attrs"]["entries"]), 2)
        self.assertEqual(stats["skipped_skills"], 1)
        self.assertNotIn("private instructions", str(docs))
        self.assertNotIn("nested", str(docs))

    def test_exclude_descendants_and_empty_refresh(self):
        self.cfg["exclude"] = [str(self.project)]
        self.cfg["projects"].append({"path": str(self.project / "sub")})
        self.cfg["skill_roots"] = {}
        self.assertEqual(scan(self.cfg)[1]["excluded"], 2)
        with self.assertRaises(ValueError):
            refresh(self.w, self.cfg)

    def test_nested_projection_and_persistence(self):
        sub = self.project / "sub"
        sub.mkdir()
        self.cfg["projects"].append({"path": str(sub)})
        snap = refresh(self.w, self.cfg)["snapshot"]
        self.assertEqual(refresh(self.w, self.cfg)["registered_or_updated"], 0)
        with Workspace(self.w.root) as other:
            self.assertEqual(overview(other)["snapshot"], snap)
            graph = other.replay(snap)
            self.assertEqual(sum(e[2] == "contains" for e in graph["edges"]), 1)
            with self.assertRaises(Denied):
                other.replay(snap, actor="analyst")
        self.cfg["projects"].pop()
        self.assertEqual(refresh(self.w, self.cfg)["left_view"], 1)
        self.assertEqual(self.w.replay(snap)["edges"], graph["edges"])

    def test_exact_memory_and_conflict(self):
        first = refresh(self.w, self.cfg)["snapshot"]
        note = self.make_note()
        saved = remember(self.w, note, expected=first)
        self.assertEqual(saved, remember(self.w, note))
        second = saved["snapshot"]
        self.assertEqual(refresh(self.w, self.cfg)["snapshot"], second)
        self.md.write_text("different")
        latest = refresh(self.w, self.cfg)
        self.assertEqual(latest["registered_or_updated"], 1)
        with self.assertRaises(StaleView):
            remember(self.w, note, expected=second)
        n = next(x for x in overview(self.w)["items"] if x["kind"] == "memory")
        self.assertEqual(n["review"], [note["skills"][0] + "@1"])
        self.assertNotIn(note["skills"][0] + "@2", self.w.replay(second)["nodes"])
        self.assertNotIn("private instructions", str(self.w.replay(second)))

    def test_static_output_and_safe_update(self):
        refresh(self.w, self.cfg)
        note = self.make_note()
        note["claim"] = "</script><script>alert('x')</script>"
        remember(self.w, note)
        target = self.base / "snapshot"
        render(self.w, target)
        self.assertNotIn(note["claim"], target.read_text(encoding="utf-8"))
        target.write_text("unrelated")
        with self.assertRaises(ValueError):
            render(self.w, target)
        self.assertEqual(target.read_text(), "unrelated")

    def test_gate_and_live_save(self):
        refresh(self.w, self.cfg)
        with DeskServer(self.w) as server:
            def request(endpoint, body, status, method="POST", **overrides):
                headers = {"Origin": server.origin, "Content-Type": "application/json",
                           "Authorization": "Bearer " + server.ticket}
                headers.update(overrides)
                response = []

                def client():
                    conn = HTTPConnection(server.host, timeout=5)
                    try:
                        conn.request(method, endpoint, json.dumps(body), headers)
                        result = conn.getresponse()
                        response.append((result.status, result.read()))
                    finally:
                        conn.close()

                thread = threading.Thread(target=client)
                thread.start()
                server.timeout = 5
                server.handle_request()
                thread.join(6)
                self.assertEqual(response[0][0], status)
                return response[0][1]

            self.assertNotIn(str(self.project).encode(), request("/", {}, 200, method="GET"))
            request("/overview", {}, 403, Authorization="")
            request("/overview", {}, 403, Origin="https://other.invalid")
            request("/note", {}, 403, Host="other.invalid")
            request("/note", {"evidence": ["x@1"]}, 400)
            listing = json.loads(request("/overview", {}, 200))
            note = dict(self.make_note(), snapshot=listing["snapshot"])
            updated = json.loads(request("/note", note, 200))
            self.assertTrue(any(x.get("claim") == note["claim"] for x in updated["items"]))
            request("/note", note, 409)
            self.assertEqual(updated["snapshot"], overview(self.w)["snapshot"])

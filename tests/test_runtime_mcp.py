import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from assetspace import Workspace
from assetspace.environments import register
from assetspace.runtime_mcp import check, export


class Fixture:
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.w = Workspace(base / "work", create=True)
        self.addCleanup(self.w.db.close)
        self.project = base / "alpha"
        self.env = self.project / "node_modules"
        self.other = base / "beta" / "node_modules"
        for p in (self.env, self.other):
            package = p / "private-package"
            package.mkdir(parents=True)
            (package / "package.json").write_text('{"version":"3.2.1"}')
        self.snap = register(self.w, [{"path": str(p)} for p in (self.env, self.other)])["snapshot"]
        rows = self.w.find(self.snap, kind="environment")["items"]
        self.ref = next(r["ref"] for r in rows if r["attrs"]["path"] == str(self.env))
        self.policy = Path(export(self.w, self.snap, "demo", refs=[self.ref])["policy"])


class PolicyTests(Fixture, unittest.TestCase):
    def test_exact_selection_and_drift(self):
        self.assertNotIn("private-package", self.policy.read_text())
        self.assertNotIn("beta", self.policy.read_text())
        self.assertEqual(self.policy.stat().st_mode & 0o777, 0o600)
        with patch("assetspace.runtime_mcp.inspect", side_effect=AssertionError):
            for p in [str(self.other.parent), str(self.project) + "/.", "*", ".", "/missing"]:
                self.assertEqual(check(self.policy, p), {"status": "unregistered", "environments": []})
            self.assertEqual(check(self.policy, str(self.project), "..")["status"], "unregistered")
        result = check(self.policy, str(self.project))
        self.assertEqual(result["status"], "present")
        self.assertNotIn("private-package", json.dumps(result))
        (self.project / "package-lock.json").write_text("new")
        self.assertEqual(check(self.policy, str(self.project))["status"], "changed")
        self.env.rename(self.project / "away")
        self.assertEqual(check(self.policy, str(self.project))["status"], "unavailable")

    def test_fail_closed(self):
        for refs in [[], ["wrong@1"], [self.ref.split("@")[0]]]:
            with self.assertRaises(ValueError):
                export(self.w, self.snap, "fail", refs=refs)
        with self.assertRaises(FileExistsError):
            export(self.w, self.snap, "demo", all_entries=True)
        with self.assertRaises(ValueError):
            export(self.w, self.snap, "../other", all_entries=True)
        self.policy.chmod(0o644)
        with self.assertRaises(ValueError):
            check(self.policy, str(self.project))

    def test_python_selection_and_policy_pinning(self):
        env = self.project / ".venv"
        (env / "bin").mkdir(parents=True)
        binary = env / "bin/python"
        binary.write_text("do not run")
        binary.chmod(0o700)
        (env / "pyvenv.cfg").write_text("version = 3.12.4")
        (env / "lib/python3.12/site-packages").mkdir(parents=True)
        latest = register(self.w, [{"path": str(p)} for p in (self.env, env)], self.snap)
        self.assertEqual(check(self.policy, str(self.project))["status"], "present")
        policy = Path(export(self.w, latest["snapshot"], "new", all_entries=True)["policy"])
        choice = check(policy, str(self.project))
        self.assertEqual(choice["status"], "choose")
        self.assertTrue(all("interpreter" not in e for e in choice["environments"]))
        python = check(policy, str(self.project), ".venv")
        self.assertEqual(python["environments"][0]["interpreter"], str(binary))
        binary.unlink()
        changed = check(policy, str(self.project), ".venv")
        self.assertEqual(changed["status"], "changed")
        self.assertNotIn("interpreter", changed["environments"][0])

    def test_no_database_required(self):
        policy = Path(export(self.w, self.snap, "all", all_entries=True)["policy"])
        self.w.db.close()
        (self.w.root / "catalog.sqlite").rename(self.w.root / "offline")
        self.assertEqual(check(policy, str(self.other.parent))["status"], "present")
        self.assertFalse((self.w.root / "catalog.sqlite").exists())


@unittest.skipUnless(importlib.util.find_spec("mcp"), "install the optional agent extra")
class RuntimeStdioTests(Fixture, unittest.IsolatedAsyncioTestCase):
    async def test_stdio_and_live_disable(self):
        from mcp import Client, StdioServerParameters
        params = StdioServerParameters(command=sys.executable, args=[
            "-B", "-m", "assetspace.runtime_mcp", str(self.policy)])
        async with Client(params) as client:
            self.assertEqual([t.name for t in (await client.list_tools()).tools], ["check_environment"])
            args = {"folder": str(self.project)}
            result = await client.call_tool("check_environment", args)
            self.assertFalse(result.is_error)
            self.assertEqual(result.structured_content["status"], "present")
            other = await client.call_tool("check_environment", {"folder": str(self.other.parent)})
            self.assertEqual(other.structured_content["status"], "unregistered")
            self.policy.unlink()
            revoked = await client.call_tool("check_environment", args)
            self.assertTrue(revoked.is_error)

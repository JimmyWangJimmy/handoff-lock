from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from assetspace import Denied, Workspace
from assetspace.__main__ import main
from assetspace.desk import overview, refresh, render
from assetspace.environments import inspect, lookup, register


def venv(directory, linked=True):
    (directory / "bin").mkdir(parents=True)
    (directory / "pyvenv.cfg").write_text("version_info = 3.13.11\n")
    (directory / "lib/python3.13/site-packages/sample-2.0.dist-info").mkdir(parents=True)
    target = directory / "bin/python"
    if linked:
        target.write_text("#!/bin/sh\ntouch should-never-execute\n")
        target.chmod(0o700)
    else:
        target.symlink_to("missing")


class EnvTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.w = Workspace(self.base / "catalog", create=True)
        self.addCleanup(self.w.db.close)
        self.project = self.base / "test space"
        self.env = self.project / ".venv"
        venv(self.env)
        self.entry = {"path": str(self.env)}
        self.lock = self.project / "uv.lock"
        self.lock.write_text("local source details")

    def test_register_and_check(self):
        r = register(self.w, [self.entry])
        snap = r["snapshot"]
        self.assertEqual(snap, "runtimes-1")
        self.assertFalse(register(self.w, [self.entry])["changed"])
        self.assertNotIn("local source details", json.dumps(self.w.replay(snap)))
        row = lookup(self.w, self.project)
        self.assertEqual(row["status"], "present")
        self.assertEqual(row["environments"][0]["count"], 1)
        self.assertEqual(lookup(self.w, self.base)["status"], "unregistered")
        with self.assertRaises(Denied):
            self.w.find(snap, actor="other")
        self.lock.write_text("new content")
        changed = lookup(self.w, self.project)["environments"][0]
        self.assertEqual(changed["status"], "changed")
        self.assertNotIn("interpreter", changed)
        with self.assertRaises(ValueError):
            register(self.w, [self.entry])
        self.assertEqual(self.w.sql("SELECT COUNT(*) FROM versions").fetchone()[0], 2)
        self.assertEqual(register(self.w, [self.entry], snap)["snapshot"], "runtimes-2")
        self.assertEqual(self.w.find(snap)["total"], 2)
        self.assertFalse(Path("should-never-execute").exists())

    def test_broken_and_recovered(self):
        binary = self.env / "bin/python"
        binary.unlink()
        binary.symlink_to("nowhere")
        self.assertEqual(inspect(self.w.root, self.entry)["status"], "broken")
        backup = self.w.root / "recovered/demo"
        venv(backup)
        register(self.w, [dict(self.entry, fallback="demo")])
        row = lookup(self.w, self.project)
        self.assertEqual(row["status"], "recovered")
        self.assertEqual(row["environments"][0]["interpreter"], str(backup / "bin/python"))
        (backup / "pyvenv.cfg").write_text("version = 3.13.10")
        self.assertEqual(lookup(self.w, self.project)["status"], "unavailable")
        with self.assertRaises(ValueError):
            inspect(self.w.root, dict(self.entry, fallback="../elsewhere"))

    def test_never_auto_choose_an_environment(self):
        env2 = self.project / ".venv-test"
        venv(env2)
        register(self.w, [self.entry, {"path": str(env2)}])
        self.assertEqual(lookup(self.w, self.project)["status"], "choose")
        self.assertNotIn("interpreter", lookup(self.w, self.project)["environments"][0])
        self.assertEqual(lookup(self.w, self.project, env2.name)["status"], "present")
        (env2 / "bin/python").unlink()
        self.assertEqual(lookup(self.w, self.project, env2.name)["status"], "changed")

    def test_explicit_paths_only(self):
        with self.assertRaises(ValueError):
            register(self.w, [self.entry] * 2)
        self.lock.unlink()
        self.lock.symlink_to(self.env / "pyvenv.cfg")
        with self.assertRaises(ValueError):
            register(self.w, [self.entry])
        alias = self.project / "link"
        alias.symlink_to(self.env, target_is_directory=True)
        with self.assertRaises(ValueError):
            register(self.w, [{"path": str(alias)}])
        self.assertEqual(lookup(self.w, self.project)["status"], "unregistered")

    def test_node_pnpm_and_external_link(self):
        deps = self.project / "node_modules"
        package = deps / ".pnpm/a/node_modules/demo"
        package.mkdir(parents=True)
        (package / "package.json").write_text('{"version":"1.2.3"}')
        (deps / "demo").symlink_to(package, target_is_directory=True)
        entry = {"path": str(deps)}
        self.assertEqual(inspect(self.w.root, entry)["packages"], ["demo@1.2.3"])
        outside = self.base / "other"
        outside.mkdir()
        (outside / "package.json").write_text("invalid")
        (deps / "other").symlink_to(outside, target_is_directory=True)
        register(self.w, [entry])
        self.assertEqual(lookup(self.w, self.project)["status"], "unverified")
        (deps / "other").unlink()
        self.assertEqual(lookup(self.w, self.project)["status"], "changed")

    def test_private_desk_and_cli(self):
        refresh(self.w, {"projects": [{"path": str(self.project)}]})
        path = self.base / "list.json"
        path.write_text(json.dumps([dict(self.entry, review=True)]))
        def cli(*args):
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(main(["--root", str(self.w.root), *map(str, args)]), 0)
            return json.loads(output.getvalue())
        snap = cli("env-index", path)["snapshot"]
        self.assertEqual(cli("env", self.project)["snapshot"], snap)
        self.assertEqual(self.w.find(snap, tag="review")["total"], 1)
        self.assertEqual(overview(self.w)["items"][0]["runtime_snapshot"], snap)
        render(self.w, self.base / "owner.html")
        self.assertNotIn("runtime_snapshot", json.dumps(self.w.replay("desk-1")))

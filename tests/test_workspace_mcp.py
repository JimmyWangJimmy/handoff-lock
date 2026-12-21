import importlib.util
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from assetspace import Workspace
from assetspace.example import populate


@unittest.skipUnless(importlib.util.find_spec("mcp"), "install the optional agent extra")
class StdioTest(unittest.IsolatedAsyncioTestCase):
    async def test_live_revoke_and_bounded_reader(self):
        from mcp import Client, StdioServerParameters
        with TemporaryDirectory() as tmp, Workspace(Path(tmp)/"catalog", create=True) as w:
            populate(w)
            server = StdioServerParameters(command=sys.executable, args=[
                "-B", "-m", "assetspace", "--root", str(w.root), "serve", "reviewer"])
            async with Client(server) as client:
                tools = (await client.list_tools()).tools
                self.assertEqual({t.name for t in tools},
                                 {"read_text", "inspect_snapshot", "compare_snapshots", "find_assets",
                                  "resume_project"})
                before = await client.call_tool("inspect_snapshot", {"snapshot": "before"})
                self.assertFalse(before.is_error)
                hits = await client.call_tool("find_assets", {"snapshot": "before", "kind": "table"})
                self.assertEqual(hits.structured_content["total"], 1)
                self.assertEqual(hits.structured_content["items"][0]["ref"], "april@1")
                request = {"snapshot": "before", "project": "survey@1"}
                brief = await client.call_tool("resume_project", request)
                self.assertEqual(brief.structured_content["total"], 2)
                self.assertTrue((await client.call_tool("resume_project", {"snapshot": "after"})).is_error)
                args = {"snapshot": "before", "ref": "april@1"}
                result = await client.call_tool("read_text", args)
                self.assertFalse(result.is_error)
                self.assertIn("12", result.content[0].text)
                after = await client.call_tool("inspect_snapshot", {"snapshot": "after"})
                self.assertTrue(after.is_error)
                w.access("reviewer", refs=["april@1"], allow=False)
                revoked = await client.call_tool("read_text", args)
                self.assertTrue(revoked.is_error)
                self.assertTrue((await client.call_tool("resume_project", request)).is_error)

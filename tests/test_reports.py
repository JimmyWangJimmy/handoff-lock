from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import unittest

from assetspace import Workspace, Denied
from examples.reports import build, render, source_rows


class AdapterTests(unittest.TestCase):
    def test_projection_is_scoped_and_paginated(self):
        with TemporaryDirectory() as tmp, Workspace(Path(tmp)/"db", create=True) as w:
            source = Path(tmp)/"seed.sqlite"
            sql = sqlite3.connect(source)
            sql.execute("""CREATE TABLE catalog(stock_code, fiscal_year, issuer, pages,
                           pdf_bytes,pdf_sha256,readback_verified,source_url)""")
            for i in range(4):
                sql.execute("INSERT INTO catalog VALUES(?,?,?,?,?,?,?,?)",
                            ("000123", 2020 + i, "Demo </script>", i+10, i+900,
                             f"{i:064x}", int(i == 2), "excluded-value"))
            sql.commit()
            sql.close()
            before = source.read_bytes()
            facts = build(w, source_rows(source))
            self.assertEqual(source.read_bytes(), before)
            self.assertEqual((facts["reports"], facts["checked"], facts["companies"]), (4, 1, 1))
            self.assertEqual(w.find("checked", actor="reviewer", kind="report")["total"], 1)
            with self.assertRaises(Denied):
                w.find("catalog", actor="reviewer", kind="report")
            first = w.find("catalog", text="demo", limit=2)
            second = w.find("catalog", text="demo", limit=2, offset=2)
            self.assertEqual(len({r["ref"] for r in first["items"]+second["items"]}), 4)
            self.assertEqual(w.find("catalog", tag="year-2023")["total"], 1)
            with self.assertRaises(ValueError):
                w.find("catalog", limit=0)
            page = Path(tmp)/"dashboard.html"
            render(w, page)
            self.assertNotIn("excluded-value", page.read_text(encoding="utf-8"))
            self.assertNotIn("Demo </script>", page.read_text(encoding="utf-8"))
            self.assertNotIn("excluded-value", str(w.replay("catalog")))

    def test_batch_is_atomic(self):
        with TemporaryDirectory() as tmp, Workspace(Path(tmp)/"db", create=True) as w:
            with self.assertRaises(ValueError):
                w.batch([{"id": "a", "kinds": ["x"]}, {"id": "a"}])
            self.assertEqual(w.search({"kind": "x"}), [])

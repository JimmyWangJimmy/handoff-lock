"""Example adapter for a trusted, read-only SQLite report index. No network."""
import argparse
from collections import Counter
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

from assetspace import Workspace
from assetspace.model import digest


def source_rows(source):
    with closing(sqlite3.connect(source.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        # No URLs, paths, credentials, archive members or file bodies in the workspace.
        rows = [dict(row) for row in db.execute("""
          SELECT stock_code, fiscal_year, issuer, pages, pdf_bytes, pdf_sha256, readback_verified
          FROM catalog ORDER BY fiscal_year, stock_code, pdf_sha256""")]
    if not rows:
        raise ValueError("empty source")
    for row in rows:
        if row["readback_verified"] not in (0, 1):
            raise ValueError("unknown readback status")
        row["readback_verified"] = bool(row["readback_verified"])
        if len(row["pdf_sha256"]) != 64 or len(bytes.fromhex(row["pdf_sha256"])) != 32:
            raise ValueError("invalid source digest")
    return rows


def report(row):
    year = str(row["fiscal_year"])
    checked = row["readback_verified"]
    return dict(id="doc-" + row["pdf_sha256"], kinds=["report", "metadata"],
                tags=["year-" + year, "readback" if checked else "unverified"],
                schemas=["reports.v1"], attrs=row)


def build(w, rows):
    w.schema("reports.v1", {
        "stock_code": {"type": "string", "required": True},
        "fiscal_year": {"type": "integer", "required": True},
        "issuer": {"type": "string", "required": True},
        "pages": {"type": "integer", "unit": "pages", "min": 1, "required": True},
        "pdf_bytes": {"type": "integer", "unit": "B", "min": 1, "required": True},
        "readback_verified": {"type": "boolean", "required": True}
    })
    w.batch(report(row) for row in rows)
    w.batch([
        dict(id="profile", kinds=["skill"], attrs={
            "operation": "profile.v1", "scope": "metadata only",
            "definition": "Count unique issuers by stock code. Sum declared pages and bytes."}),
        dict(id="review", kinds=["project"], attrs={"goal": "Review previously checked archives"},
             links=[{"role": "method", "ref": "profile@1"},
                    {"role": "sample", "query": {"kind": "report", "tag": "readback"}}]),
        dict(id="coverage", kinds=["project"], attrs={"goal": "Measure total catalog coverage"},
             links=[{"role": "method", "ref": "profile@1"},
                    {"role": "population", "query": {"kind": "report"}}]),
        dict(id="library", kinds=["project"], attrs={"goal": "Compare two sampling scopes"},
             links=[{"role": "census", "ref": "coverage"}, {"role": "audit", "ref": "review"}])
    ])
    for asset, snapshot in (("review", "checked"), ("library", "catalog")):
        graph = w.freeze(asset, snapshot)
        w.access("reviewer" if asset == "review" else "analyst",
                 refs=list(graph["nodes"]), snapshots=[snapshot])
    w.freeze("coverage", "all-reports")
    graph = w.replay("catalog")
    docs = graph["documents"]
    selected = [docs[k]["attrs"] for k in docs if "report" in docs[k]["kinds"]]
    audited = {dest for _, _, role, dest in graph["edges"] if role == "sample"}
    if len(selected) != len(rows) or len(audited) != sum(r["readback_verified"] for r in rows):
        raise ValueError("selection mismatch")
    facts = dict(reports=len(selected), companies=len({r["stock_code"] for r in selected}),
                 pages=sum(r["pages"] for r in selected), bytes=sum(r["pdf_bytes"] for r in selected),
                 by_year=dict(Counter(str(r["fiscal_year"]) for r in selected)), checked=len(audited))
    w.batch([
        dict(id="summary", kinds=["artifact", "data"], attrs=facts,
             links=[dict(role="input", ref=k) for k in sorted(graph["nodes"])
                    if "report" in docs[k]["kinds"]] + [dict(role="method", ref="profile@1")]),
        dict(id="scope-note", kinds=["memory"],
             attrs={"claim": "Catalog presence alone does not establish archive readback.",
                    "scope": "historical index flags", "snapshot": "catalog"},
             links=[{"role": "evidence", "ref": "summary@1"}]),
        dict(id="follow-up", kinds=["project"], attrs={"goal": "Plan a future coverage check"},
             links=[{"role": "baseline", "ref": "summary@1"},
                    {"role": "caution", "ref": "scope-note@1"}])
    ])
    w.freeze("follow-up", "follow-up")
    return facts


def render(w, target):
    data = w.replay("catalog", verify=False)
    facts = w.replay("follow-up", verify=False)["documents"]["summary@1"]["attrs"]
    rows = [{key: value for key, value in d["attrs"].items() if key != "pdf_sha256"}
            for d in data["documents"].values() if "report" in d["kinds"]]
    raw = json.dumps(dict(rows=rows, facts=facts), ensure_ascii=False).replace("<", r"\u003c")
    template = Path(__file__).with_name("reports.html").read_text(encoding="utf-8")
    with os.fdopen(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600),
                   "w", encoding="utf-8") as out:
        out.write(template.replace("/*DATA*/", raw))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("--root", type=Path, default=Path(".assetspace"))
    args = p.parse_args()
    with args.source.open("rb") as stream:
        before = digest(stream)
    rows = source_rows(args.source)
    with Workspace(args.root, create=True) as w:
        facts = build(w, rows)
        render(w, w.root/"reports.html")
    with args.source.open("rb") as stream:
        if digest(stream) != before:
            raise ValueError("source changed during the run, review before using results")
    print(json.dumps(facts, indent=2))


if __name__ == "__main__":
    main()

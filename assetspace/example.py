"""Synthetic workspace, entirely local. The same bytes serve several purposes."""
from tempfile import TemporaryDirectory
from pathlib import Path

from .compute import run


def populate(w):
    def put(asset, kind, links=(), attrs=None, **kwargs):
        return w.put(dict(id=asset, kinds=[kind], attrs=attrs or {},
                          links=[dict(role=role, ref=target) for role, target in links]), **kwargs)

    w.schema("survey.v1", {"year": {"type": "integer", "min": 2000, "required": True},
                           "unit": {"type": "string", "required": True}})
    w.schema("memory.v1", {"claim": {"type": "string", "required": True},
                           "confidence": {"type": "number", "min": 0, "max": 1}})
    with TemporaryDirectory() as scratch:
        path = Path(scratch) / "monthly.csv"

        def monthly(asset, count, base=0):
            path.write_text(f"count\n{count}\n", encoding="utf-8")
            return w.put(dict(id=asset, kinds=["data", "table"], tags=["survey"],
                              attrs={"year": 2026, "unit": "visits"}, schemas=["survey.v1"]),
                         path, base=base)

        monthly("april", 12)
        put("sum", "skill", attrs={"operation": "sum-integers.v1", "column": "count",
                                   "purpose": "Sum each selected revision once."})
        w.put(dict(id="observation", kinds=["memory"], schemas=["memory.v1"],
                   attrs={"claim": "April had 12 visits in the first release.", "confidence": 1},
                   links=[{"role": "evidence", "ref": "april@1"}]))
        w.put(dict(id="survey", kinds=["project"], attrs={"goal": "Count recorded visits."},
                   links=[{"role": "input", "query": {"tag": "survey"}},
                          {"role": "method", "ref": "sum@1"}]))
        put("audit", "project", [("evidence", "april@1"), ("check", "sum@1"),
                                 ("finding", "observation")],
            {"goal": "Reproduce the original number.", "state": "archived"})
        put("brief", "project", [("baseline", "audit"), ("current", "survey")],
            {"goal": "Explain changes between releases.", "state": "active"})

        original = w.freeze("brief", "before")
        first = run(w, "before", "survey@1", "input", "count", "original-total")
        monthly("april", 21, 1)
        monthly("may", 7)
        updated = w.freeze("brief", "after")
        latest = run(w, "after", "survey@1", "input", "count", "updated-total")

    put("comparison", "project", [("previous", first["output"]), ("latest", latest["output"])],
        {"goal": "Compare the two verified totals."})
    w.freeze("comparison", "results")
    w.access("reviewer", refs=original["nodes"], snapshots=["before"])
    w.access("analyst", refs=sorted(set(original["nodes"]) | set(updated["nodes"])),
             snapshots=["before", "after"])
    return {"original": first, "refreshed": latest,
            "changes": w.compare("before", "after"),
            "snapshots": ["before", "after", "results"]}

"""One host-defined, bounded local operation. No execution of asset text."""
import csv
import hashlib
import io
import re

from .model import encode, normalize

MAX_BYTES = 8 * 1024 * 1024


def plan(workspace, snapshot, project, role, column):
    graph = workspace.replay(snapshot, verify=False)
    if project not in graph["nodes"] or not column:
        raise ValueError("specify an exact project revision and a column")
    refs = sorted({target for src, _, r, target in graph["edges"]
                   if src == project and r == role})
    if not refs or any(graph["nodes"][ref]["size"] is None for ref in refs):
        raise ValueError("select at least one file by direct role")
    return dict(snapshot=snapshot, project=project, operation="sum-integers.v1",
                role=role, column=column, inputs=refs, executor="local",
                input_bytes=sum(graph["nodes"][ref]["size"] for ref in refs),
                limit_bytes=MAX_BYTES, network=False)


def run(workspace, snapshot, project, role, column, output):
    task = plan(workspace, snapshot, project, role, column)
    if task["input_bytes"] > MAX_BYTES:
        raise ValueError("local compute budget exceeded")
    total = count = 0
    for ref in task["inputs"]:
        raw = workspace.read(snapshot, ref, limit=MAX_BYTES)
        rows = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        header = next(rows, [])
        if header.count(column) != 1:
            raise ValueError("missing or ambiguous column")
        index = header.index(column)
        for row in rows:
            if len(row) != len(header) or not re.fullmatch(r"-?[0-9]{1,30}", row[index]):
                raise ValueError("expected rectangular CSV with decimal integers")
            total += int(row[index])
            count += 1
    result = {"sum": total, "rows": count}
    data = (encode(result) + "\n").encode()
    doc = dict(id=output, kinds=["artifact", "data"],
               attrs=dict(task=task, result=result, result_sha256=hashlib.sha256(data).hexdigest()),
               links=[dict(role="derived-from", ref=r) for r in task["inputs"]])
    with workspace._transaction("compute", output):
        ref = workspace._publish(normalize(doc), io.BytesIO(data), 0, "local")
    return dict(output=ref, **result)

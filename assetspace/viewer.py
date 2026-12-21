"""Write a standalone offline view from two explicit authorized selections."""
import json
import os
from pathlib import Path


def export(workspace, before, after, output, actor="owner", *, example=None):
    delta = workspace.compare(before, after, actor=actor)
    graphs = [workspace.replay(s, actor=actor, verify=False) for s in (before, after)]
    payload = json.dumps(dict(names=[before, after], graphs=graphs, delta=delta, example=example),
                         ensure_ascii=False, allow_nan=False).replace("<", r"\u003c")
    template = Path(__file__).with_name("viewer.html").read_text(encoding="utf-8")
    with os.fdopen(os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600),
                   "w", encoding="utf-8") as f:
        f.write(template.replace("/*DATA*/", payload))

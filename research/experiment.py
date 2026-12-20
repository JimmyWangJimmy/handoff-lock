"""Run 64 independent histories. All comparison policies live in this harness only."""
import argparse
import csv
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import wave
import struct

from stillref import Catalog, sha, checked_bytes

ROOT = Path(__file__).resolve().parent
CHANGES = ["leave", "join", "revise", "move", "revoke", "damage"]
ARMS = ["query", "head", "path", "cached", "pin"]
KEY = "field.series"
FILES = ["A.txt", "B.csv", "C.wav", "D.json", "E.bin", "F.txt"]


def sound():
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setparams((1, 2, 8000, 0, "NONE", ""))
        f.writeframes(struct.pack("<8h", 0, 230, 460, 230, 0, -230, -460, -230) * 100)
    return out.getvalue()


DATA = [b"Wind from the east.\n", b"hour,rain_mm\n5,2\n", sound(),
        b'{"habitat":"reed"}', bytes(range(64)), b"Added after the handoff."]
MEDIA = ["text/plain", "text/csv", "audio/wav", "application/json",
         "application/x-field-observation", "text/plain"]


def history(root, flags, live=None):
    c = Catalog(root / "catalog.sqlite")
    c.term(KEY, "Dawn survey")
    paths = [root / name for name in FILES]
    ids = []
    for i, p in enumerate(paths):
        p.write_bytes(DATA[i])
        asset, rev = c.register(p, media=MEDIA[i], attrs={"station": "N", "slot": i})
        ids.append(asset)
        for who in ("scout", "analyst"):
            c.grant(who, asset, rev)
        if i != 5:
            c.classify(asset, KEY)
    run = c.freeze("scout", KEY)
    c.share(run, "analyst")
    pins = c.sql("""SELECT i.asset,i.rev,r.path,r.digest FROM item i
                    JOIN revision r USING(asset,rev) WHERE run=?""", (run,)).fetchall()
    cached = {(x, v): c.allowed("analyst", x, v) for x, v, _, _ in pins}
    # A display label changes in every history. The term ID stays the same.
    c.term(KEY, "Wetlands • early shift")
    if "leave" in flags:
        c.classify(ids[0], KEY, False)
    if "join" in flags:
        c.classify(ids[5], KEY)
    if "revise" in flags:
        later = root / "revised.csv"
        later.write_bytes(b"hour,rain_mm\n5,20\n")
        c.grant("analyst", *c.register(later, asset=ids[1], media=MEDIA[1]))
    if "move" in flags:
        target = root / "vault.wav"
        paths[2].rename(target)
        c.relocate(ids[2], 1, target)
        paths[2].write_bytes(b"unrelated replacement")
    if "revoke" in flags:
        c.grant("analyst", ids[3], 1, False)
    if "damage" in flags:
        paths[4].write_bytes(b"damaged")
    c.close()
    # Reopen as a separate worker. No in-memory content survives the handoff.
    c = Catalog(root / "catalog.sqlite")
    try:
        observed = {}
        for arm in ARMS:
            if arm == "pin":
                receipts, payload = c.replay("analyst", run, include_bytes=True)
                raw = {r["asset"]: (r["status"], r["rev"], payload.get((r["asset"], r["rev"])))
                       for r in receipts}
            else:
                raw = {}
                selected = c.selection(KEY) if arm == "query" else [(x, v) for x, v, _, _ in pins]
                for x, v in selected:
                    if arm == "head":
                        v = c.sql("SELECT MAX(rev) FROM revision WHERE asset=?", (x,)).fetchone()[0]
                    allowed = cached[x, v] if arm == "cached" else c.allowed("analyst", x, v)
                    if not allowed:
                        raw[x] = ("denied", v, None)
                        continue
                    if arm == "path":
                        path, digest = next((p, h) for a, _, p, h in pins if a == x)
                    else:
                        path, digest = c.sql("SELECT path,digest FROM revision WHERE asset=? AND rev=?",
                                             (x, v)).fetchone()
                    state, data = checked_bytes(path, digest)
                    raw[x] = (state, v, data)
            observed[arm] = [score(i, raw.get(x), flags) for i, x in enumerate(ids)]
            if live is not None:
                live[arm] = [score_live(i, raw.get(x), flags) for i, x in enumerate(ids)]
        return observed
    finally:
        c.close()


def score_live(i, result, flags):
    """Negative control: request the current collection and current heads."""
    if i == 0 and "leave" in flags:
        return "absent" if result is None else "extra"
    if i == 5 and "join" in flags:
        return "ok" if result == ("ok", 1, DATA[5]) else "missing"
    if i == 1 and "revise" in flags:
        return "ok" if result == ("ok", 2, b"hour,rain_mm\n5,20\n") else "substituted"
    return score(i, result, flags)


def score(i, result, flags):
    # The oracle uses literal initial bytes and the event mask, never the database.
    if i == 5:
        return "extra" if result is not None else "absent"
    if result is None:
        return "missing"
    state, rev, data = result
    if i == 3 and "revoke" in flags:
        if data is not None:
            return "stale_grant"
        return "denied" if state == "denied" and rev == 1 else "wrong_status"
    if i == 4 and "damage" in flags:
        return "integrity" if state == "integrity" and data is None and rev == 1 else "unsafe"
    if state != "ok":
        return "blocked"
    if rev != 1:
        return "substituted"
    return "ok" if data == DATA[i] else "unsafe"


PASS = {"ok", "denied", "integrity", "absent"}


def run_all():
    traces = []
    for mask in range(64):
        events = [event for b, event in enumerate(CHANGES) if mask & (1 << b)]
        with TemporaryDirectory() as tmp:
            live = {}
            replay = history(Path(tmp), events, live)
            traces.append(dict(mask=mask, events=events, arms=replay, live=live))
    return traces


def summarize(traces):
    rows = []
    for arm in ARMS:
        runs = [t["arms"][arm] for t in traces]
        cells = [x for row in runs for x in row]
        rows.append(dict(strategy=arm, exact=sum(set(row) <= PASS for row in runs),
                         live_exact=sum(set(t["live"][arm]) <= PASS for t in traces),
                         **{k: cells.count(k) for k in ["ok","missing","extra","substituted",
                            "blocked","stale_grant","denied","integrity","wrong_status","unsafe"]}))
    return rows


def artifacts(traces):
    rows = summarize(traces)
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    source = (ROOT / "docs/template.html").read_text(encoding="utf-8")
    compact = json.dumps(traces, separators=(",", ":"))
    return {"experiments/summary.csv": stream.getvalue(),
            "experiments/traces.json": json.dumps(traces, indent=2) + "\n",
            "docs/index.html": source.replace("/*TRACES*/[]", compact)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    opt = ap.parse_args()
    traces = run_all()
    for r in summarize(traces):
        print("{strategy:<8} {exact:2d}/64 replay  {live_exact:2d}/64 live   {ok:3d} original reads   {stale_grant:2d} stale grants".format(**r))
    if opt.write or opt.check:
        for name, data in artifacts(traces).items():
            p = ROOT / name
            if opt.write:
                p.write_bytes(data.encode())
            elif not p.exists() or p.read_text(encoding="utf-8") != data:
                raise SystemExit("artifact drift: " + name)

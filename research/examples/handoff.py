"""Try two different readers against a source that moves mid-project."""
from pathlib import Path
import sys
import tempfile
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from stillref import Catalog

with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    db = root / "demo.sqlite"
    original = root / "rain.csv"
    original.write_text("rain_mm\n2\n")
    c = Catalog(db)
    c.term("station.north", "North")
    a, v = c.register(original, attrs={"instrument": "gauge"}, media="text/csv")
    c.classify(a, "station.north")
    c.grant("scout", a, v)
    run = c.freeze("scout", "station.north")
    c.share(run, "analyst")
    print("Shared reference only:", c.replay("analyst", run)[0]["status"])
    c.grant("analyst", a, v)
    c.term("station.north", "Northern wetlands")
    c.classify(a, "station.north", False)
    moved = original.rename(root / "vault.csv")
    c.relocate(a, v, moved)
    original.write_text("rain_mm\n20\n")
    c.register(original, asset=a, media="text/csv")
    c.close()
    c = Catalog(db)
    receipt, data = c.replay("analyst", run, include_bytes=True)
    print("Path now reads:", original.read_text().splitlines()[-1])
    print("Handoff reads:", data[(a, v)].decode().splitlines()[-1])
    c.grant("analyst", a, v, False)
    print("After revocation:", json.dumps(c.replay("analyst", run)))
    c.close()

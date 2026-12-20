# StillRef · the research track

A correction changed a reading from 2 to 20. An auditor needs the old value to reproduce last week's chart. A forecaster needs the correction. Both asked to use the survey data.

This directory contains the original local SQLite prototype. The root CLI detects changes. This prototype studies a different operation, resolving the selection and precise revision recorded at handoff while checking current file permissions in a simulated host.

From this directory, run the following with Python 3.9+.

```sh
python3 examples/handoff.py
python3 experiment.py --check
python3 -m unittest discover -s tests
```

Open [docs/index.html](docs/index.html) locally for a Chinese-language interactive replay. It is generated from [the traces](experiments/traces.json). To change it, edit docs/template.html and run python3 experiment.py --write. The optional UI smoke test uses node tests/check_demo.js.

## The result changes with the question

| Rule | Reproduce the previous selection | Refresh with current data |
|---|---:|---:|
| Current query | 8/64 | 64/64 |
| Fixed membership, current versions | 32/64 | 16/64 |
| Historical paths and digests | 32/64 | 4/64 |
| Fixed revisions, old grants | 32/64 | 4/64 |
| Fixed revisions, live grants | 64/64 | 8/64 |

These are exact outcomes over a constructed six-switch fixture. The expected answers differ in 56 of the 64 histories. This is a test of task definitions, not an accuracy claim about AI models or the root CLI. All data are synthetic.

Only run owner operations with trusted paths and principals. The prototype accepts a caller-provided identity and does not authenticate users or secure a shared filesystem. The intentionally stale authorization control exists only in the experiment. See [architecture and limitations](docs/ARCHITECTURE.md) and the [proposed follow-up study](PROTOCOL.md).

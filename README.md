# Composable asset workspace

Use the [local project desk](docs/DESK.zh.md) to record the next step, associate installed skills and flag changed references on resume. The optional browser UI runs on loopback and uses a local owner session.

[Check existing Python and Node environments](docs/ENVIRONMENTS.md) before setting up another one. The owner CLI detects changed manifests and broken interpreter links.

**When a project ends, which parts can the next one reuse?**

A project is an asset. Other projects can reference it alongside data, memories, skills and results. An audit can keep yesterday's evidence while an analysis picks up today's corrections. Both point to the same library.

[中文设计与使用](docs/WORKSPACE.zh.md) · [Python API](assetspace/catalog.py) · [Example](assetspace/example.py) · [Research](research/README.md)

## Run the development preview

From this checkout, use Python 3.9+ with no runtime dependencies for the core. The optional HTML view is in Chinese.

```sh
python3 -m assetspace demo --view demo.workspace.html
python3 -m assetspace --root lab seed
python3 -m assetspace --root lab compare before after --actor analyst
python3 -m assetspace --root lab find before --kind table --actor reviewer
python3 -m assetspace --root lab plan after survey@1 input count
python3 -m assetspace --root lab sum after survey@1 input count rerun
```

The first command runs in a temporary directory and saves an offline view. The remaining commands use a new directory named lab. April changes from 12 to 21 and May adds 7. The new calculation returns 28. The audit retains 12. The output becomes another asset with precise input references.

A revision pins a definition. A snapshot pins the entire resolved graph, including query results. Each reader needs the snapshot and all its exact members. A revoked grant blocks the selection. Local owner commands and SQLite files are trusted. Protect them from readers. Exported HTML contains metadata and cannot be revoked.

The core includes a versioned SQLite catalog, open field definitions, local file replicas, a bounded local calculation and optional read-only MCP tools. The [SQLite example](examples/reports.py) illustrates one domain adapter. Remote storage, cloud billing, remote dispatch and operating-system isolation remain outside this preview.

The original file checker below is an independent component and still works as a single file.

---

# handoff.lock

[![Test](https://github.com/JimmyWangJimmy/handoff-lock/actions/workflows/test.yml/badge.svg)](https://github.com/JimmyWangJimmy/handoff-lock/actions/workflows/test.yml)

**Your agent remembers yesterday’s files. Do they still match?**

Pin the inputs behind a task. When you come back in another session, run one command to see what changed, which work depends on it, and what you can still reuse.

[中文](README.zh-CN.md) · [File format](docs/FORMAT.md) · [Agent recipes](docs/AGENTS.md) · [Research](research/README.md) · [MIT](LICENSE)

![A changed CSV makes analyze stale and blocks publish. The independent design task stays OK.](docs/handoff.svg)

## Try it in 20 seconds

```sh
git clone https://github.com/JimmyWangJimmy/handoff-lock.git
cd handoff-lock
python3 handoff.py demo
```

```text
STALE    analyze  changed sample.csv
OK       design
BLOCKED  publish  review analyze
```

The demo changes **12 to 21** in a temporary CSV. Same path, same length, different bytes. It leaves your project alone.

Python 3.9+ · standard library only at runtime · offline · no account, hooks, telemetry or daemon. Copy [handoff.py](handoff.py) into your project, or install the CLI from a checkout with `pipx install .` and use `handoff-lock` in place of `python3 handoff.py`.

## Run it on a real task

A coding agent reviews an API contract and a fixture. Another agent uses the review to write a migration guide. The fixture changes between sessions, but the review still looks convincing.

Run these commands from the same directory in your own project. Substitute your actual files.

```sh
# After reviewing the contract and sample
handoff-lock pin review api/schema.json fixtures/sample.json

# After drafting the guide, record its own file plus the prerequisite
handoff-lock pin guide docs/migration.md --after review

# In the next session, before relying on the guide
handoff-lock check guide
handoff-lock check guide --json
```

The tool records project-relative filenames, SHA-256 digests and dependencies in one **handoff.lock** file. It stores no file contents. Copy the lock and matching project tree to another checkout or give the next tool access to the same directory.

| Result | What happened | Next action |
|---|---|---|
| `OK` | Declared inputs and dependencies still match | Reuse within the declared scope |
| `STALE` | A file changed, disappeared, became unreadable, or an upstream baseline changed | Re-read or regenerate this task |
| `BLOCKED` | A prerequisite needs review | Resolve the prerequisite first |

**A re-pin is a decision.** After reviewing the changed inputs, replace the upstream record using the full list. The guide will still need its own review, even if the Markdown file has not changed.

```sh
handoff-lock pin review api/schema.json fixtures/sample.json --replace
handoff-lock check guide
# STALE    guide  new baseline review

# Only after checking or regenerating the guide
handoff-lock pin guide docs/migration.md --after review --replace
handoff-lock check
```

## Give this instruction to your agent

```text
Before resuming, run handoff-lock check --json in the project root.
If it exits 1, show which inputs changed and trace blocked tasks back
to their prerequisites. Re-read those inputs before relying on old notes.
If it exits 2, report the problem. Never re-pin merely to make a check pass.
```

[Recipes for AGENTS.md, CLAUDE.md and CI](docs/AGENTS.md) include a copyable example. Agents do not need to share a chat history, a model provider, or a database.

## When it earns its keep

- You need to know which conclusions depend on a modified file, including an untracked dataset, screenshot, transcript or benchmark.
- An agent hands work to a human reviewer, who hands it to a different tool.
- A long-running task resumes in another worktree. You want to verify just its inputs.

Use **Git** to review and recover changes. Use a build system when the dependency graph is already executable. Use DVC for versioned datasets and remotes. Use handoff.lock for a selective record of the files behind a decision, including work that lives outside a build graph. A one-off edit may need none of this.

## What a green check means

Only declared paths count. New files, environment variables, prompts, external APIs and assumptions are invisible unless represented by a listed file. Pin an explicit inventory if membership matters. Matching bytes cannot establish correctness, permission or safety. Changes after checking are possible. There is no automatic agent interception, backup, historical restore or writer lock on your inputs.

Check a **trusted** lock in a trusted workspace. Review filenames and digests before sharing. A malicious writer with access to the lock can change expectations. See [scope and failure modes](docs/FORMAT.md).

## Under the hood

Each task records its direct input digests and a digest of each prerequisite's complete record. Checks traverse dependencies first and hash shared files once per invocation. Re-pinning an upstream task with new inputs changes its record digest. A downstream record stays unchanged until explicitly reviewed.

The [StillRef research prototype](research/README.md) explores a related question. Should an agent reproduce a past selection or refresh it? It includes a separate local catalog, a six-switch experiment and an offline viewer. Its access-control model is **not** part of this CLI.

## Development

```sh
python3 -m unittest discover -s tests
cd research
python3 -m unittest discover -s tests
python3 experiment.py --check
```

Start with a [small counterexample](CONTRIBUTING.md). A good bug report is a sequence of file edits and the task you expected to stay valid.

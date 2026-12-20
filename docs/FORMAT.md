# handoff.lock v1

The working directory is the project root. No upward search. An input is an explicitly named regular file under that root. The format is UTF-8 JSON. Version 1 uses two root fields, `version` (integer 1) and `tasks` (a nonempty object). Task identifiers match `[A-Za-z0-9][A-Za-z0-9_.-]{0,79}`.

Example for a single empty file named sample.csv:

```json
{
  "tasks": {
    "analyze": {
      "after": {},
      "inputs": {
        "sample.csv": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
      }
    }
  },
  "version": 1
}
```

Every task has exactly two maps. At least one map must contain an entry.

- **inputs** maps a project-relative file name to the lowercase hex SHA-256 of its complete bytes. Use plain slash-separated paths. Links, parent references, absolute names, dot segments, the Git metadata directory and reserved lock paths are rejected. File modes, time stamps, line-ending equivalence and Unicode normalization do not participate in the digest. Use identical files across machines.
- **after** maps each direct prerequisite task name to the lowercase hex SHA-256 of that task's record at review time. In Python, serialize the record with `json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")`. Hash the two maps together without the task name, trailing newline or wrapper. The map key binds the prerequisite name.

The dependency graph must be acyclic and complete. Re-pinning with identical inputs and dependencies is deterministic. Content restored byte-for-byte counts as matching. A pin replaces a whole record only with --replace. A changed upstream record does not silently update stored downstream digests. An upstream review with unchanged inputs cannot express a conceptual change by itself. Pin a revised decision note or output when that distinction matters.

## Check results

Run `handoff-lock check [TASK ...] --json`. With no task names the CLI evaluates every task. With names, it checks their transitive prerequisites as well. The JSON keys are sorted for reproducibility. Consumers should follow dependency fields rather than treating object order as an execution order.

| Field | Meaning |
|---|---|
| status | ok or review |
| checked_files | Number of distinct path strings checked |
| tasks.NAME.inputs | Only mismatching paths, with changed, missing or unreadable reasons |
| tasks.NAME.repinned | Prerequisites whose recorded baseline changed |
| tasks.NAME.blocked_by | Direct prerequisites that themselves need review |
| tasks.NAME.status | stale if any direct input or baseline differs, otherwise blocked if any prerequisite needs review, otherwise ok |

Check exits 0 on a match, 1 on review and 2 on invalid input or operational failure. Runtime errors with --json go to stderr. Command-line usage errors use argparse text. Demo deliberately exits 0 after showing a simulated mismatch. Pin exits 0 after writing.

## Limits

The lock is a local file, not an attestation. Only use trusted manifests in a trusted tree. A person who can edit both files and the lock can change expectations. Never use the result as an authorization, release signature or permission to run a command. File names, task names and hashes may disclose sensitive facts. Treat them as data. There is no .gitignore filtering of explicitly requested files. The tool has no network calls, repo crawler or hidden startup scan.

Concurrent pin writers coordinate using exclusive creation of handoff.lock.writing, then an atomic rename on the same filesystem. After a crash, inspect any leftover writing file and confirm no writer is active before cleaning it up. The CLI checks stamps during hashing but cannot give a consistent filesystem snapshot or protect against malicious concurrent substitutions. There is a 16 MiB manifest limit. A check reads each distinct declared path once in 1 MiB blocks. Runtime scales with total bytes read plus graph traversal and sorting.

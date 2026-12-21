# Find a project's environment before installing more packages

A second assistant picking up a repository often sees a lockfile, several environments, and no record of which one was used. AssetSpace keeps a versioned local inventory. Each lookup compares the current environment with its recorded metadata. It never starts the project's interpreter or runs a package manager.

## Try it in a new empty directory

With AssetSpace installed, run the following commands on macOS or Linux. The fixture uses only the Python standard library.

```sh
assetspace init
mkdir example
python3 -m venv --without-pip example/.venv
python3 -c 'import json,pathlib; print(json.dumps([{"path":str(pathlib.Path("example/.venv").resolve())}]))' > environments.json
assetspace env-index environments.json
assetspace env example
echo "# change" > example/requirements.txt
assetspace env example
assetspace find runtimes-1 --kind environment
```

The second lookup reports `changed` and withholds the interpreter path. The snapshot still describes the original environment. Review the change before accepting the new baseline with `assetspace env-index environments.json --expect runtimes-1`.

## Using an existing workspace

Keep the JSON list private. Each entry contains an absolute directory path or a path starting with `~/`. Use a POSIX virtual environment or a directory named `node_modules`. Optional `review: true` marks a candidate for manual review. AssetSpace never infers permission to remove files from that label. Reindexing takes the entire list, including unchanged entries. It rejects duplicate paths and stale replacements. An unchanged index reuses its prior snapshot.

Run the owner's command with an explicit catalog when working elsewhere.

```sh
assetspace --root /path/to/catalog env "$PWD"
assetspace --root /path/to/catalog env "$PWD" --name .venv
```

Read the JSON `status` even when the process exits successfully. The lookup matches the environment's immediate parent. A monorepo may contain several independent package directories.

| Status | Next action |
| --- | --- |
| present | Inspect the environment selected for this task. Verify it with project tests before relying on it. |
| recovered | An independently prepared recovery environment matched the recorded version and distribution names. Use the returned interpreter for the current task. |
| choose | Multiple entries matched. Select one by directory name. |
| changed | Compare dependency inputs or installed metadata with the prior snapshot. |
| unregistered | Check the package directory and registration list first. |
| broken, unavailable, unverified | Inspect missing files, interpreter links or unsupported layouts before running code. |

## Evidence and boundaries

- The input hashes cover known manifest and lockfile names directly beside the environment. Parent workspaces, nested includes and user-specific build options may change independently.
- Python inventory uses the version in pyvenv.cfg, the interpreter link target and distribution directory names. Executable presence does not establish compatibility or authenticity.
- Node inventory uses visible top-level package versions and selected installation marker hashes. Links into the same .pnpm directory are supported. Other links are skipped and reported. Neither inventory proves package file integrity.
- Optional recovery uses a user-prepared directory at `CATALOG/recovered/NAME`. Set `fallback` to that name. AssetSpace checks interpreter availability, version and distribution names. It never rewrites the broken environment. Use a trusted source and verify imports separately.
- A snapshot contains local paths and metadata. It cannot recreate source code, data, native dependencies or credentials. Keep the database, HTML exports and CLI private. The owner desk adds environment hints at display time. A previously granted project snapshot does not acquire them. Existing MCP readers need separate explicit grants for the runtime snapshot and its exact revisions.

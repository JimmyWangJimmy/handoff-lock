# Contributing

Show the smallest reproducible handoff where reality and the tool disagree. Include synthetic files, the original pin commands, what changed and the result you expected. Leave credentials, real lockfiles, transcripts and private paths out of issues.

Run `python3 -m unittest discover -s tests` from the root. Keep the CLI dependency-free at runtime, offline and usable as a single file. Test both the failure and the recovery path. For changes to the research prototype see [its reproduction notes](research/README.md).

Useful first contributions include Windows filesystem coverage, compatibility fixtures for other languages and documentation for another agent host. Discuss changes to the lock format before implementing them.

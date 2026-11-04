---
name: build-cleanup
description: After a run's PR merged (or closed) — remove its worktree and branch and archive the run folder. Usage — /harness:build-cleanup <TICKET> [--closed]
disable-model-invocation: true
argument-hint: <TICKET> [--closed]
---

# Build cleanup

Typing this command is the owner's yes for the whole cleanup, so it runs start to finish without asking again.

1. Run `python3 "<base directory of the build skill>/scripts/harness.py" cleanup <T> [--closed]`. The build skill sits next to this one, at `../build`.
2. On `CLEANED`, report the archive path in one line.
3. On `FAIL`, report the reason and stop. A PR that hasn't merged, or a worktree with uncommitted changes, belongs to the owner. Leave both as they are.

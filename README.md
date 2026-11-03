# harness

A Claude Code plugin that turns one ticket into one worktree and one proven draft PR. The run is goal-first, and every rule is a script that exits non-zero when broken. It's distilled from the three blueprint documents in this folder. Vocabulary is in [CONTEXT.md](CONTEXT.md), and decisions are in [docs/adr/](docs/adr/).

## What's here (v0.3, build-order steps 1–3)

| Piece | Path |
|---|---|
| `/build <T>`: the goal-first run | `skills/build/SKILL.md` |
| `/build-cleanup <T>`: after merge | `skills/build-cleanup/SKILL.md` |
| `/harness-init`: bootstrap a repo (config, secret deny rules, excludes, review checks, doctor, backup) | `skills/harness-init/SKILL.md` |
| Run-state and checkers (`init`, `lane`, `clarify`, `prove`, `verify-index`, `review`, `pr`, `done`, …) | `skills/build/scripts/harness.py` |
| Reviewer agents: plan (Opus), code (Opus), fresh-eyes (Sonnet) | `agents/` |
| Guard hook: secrets, shell hygiene, draft-only, main-tree edits | `hooks/` |
| Generic adapter: detects typecheck/lint/test commands and test counts (node, python, go, rust, make) | `skills/build/scripts/adapters/generic.py` |

Planned next, in order: iOS adapter → `/hub` → spec pipeline → retro and scorecard.

## Try it in a repo

1. Load the plugin for a session:
   ```bash
   claude --plugin-dir /Users/jale/Documents/autopilot
   ```
2. In the target repo's main checkout, run `/harness-init`. It detects commands, asks whether the repo is team or solo, whether it moves money, and for past bugs, then writes `.harness/` and passes `doctor --full`.
3. Write a contract at `tickets/<T>.md` ([format](skills/build/references/ticket-contract.md)), then run `/build <T>`.

## Changing the plugin

Run the selftest after every change:

```bash
python3 selftest.py
```

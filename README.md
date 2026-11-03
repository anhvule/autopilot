# harness

A Claude Code plugin that turns one ticket into one worktree and one proven draft PR. The run is goal-first, and every rule is a script that exits non-zero when broken. It's distilled from the three blueprint documents in this folder. Vocabulary is in [CONTEXT.md](CONTEXT.md), and decisions are in [docs/adr/](docs/adr/).

## What's here (v0.2, build-order steps 1–2)

| Piece | Path |
|---|---|
| `/build <T>`: the goal-first run | `skills/build/SKILL.md` |
| `/build-cleanup <T>`: after merge | `skills/build-cleanup/SKILL.md` |
| Run-state and checkers (`init`, `lane`, `clarify`, `prove`, `verify-index`, `review`, `pr`, `done`, …) | `skills/build/scripts/harness.py` |
| Reviewer agents: plan (Opus), code (Opus), fresh-eyes (Sonnet) | `agents/` |
| Guard hook: secrets, shell hygiene, draft-only, main-tree edits | `hooks/` |
| Generic adapter: detects typecheck/lint/test commands and test counts (node, python, go, rust, make) | `skills/build/scripts/adapters/generic.py` |

Planned next, in order: `/harness-init` → iOS adapter → `/hub` → spec pipeline → retro and scorecard.

## Try it in a repo

1. Load the plugin for a session:
   ```bash
   claude --plugin-dir /Users/jale/Documents/autopilot
   ```
2. Until `/harness-init` exists, copy [templates/config.toml](templates/config.toml) into the target repo as `.harness/config.toml`. Fill in `[commands]` from the output of `python3 /Users/jale/Documents/autopilot/skills/build/scripts/harness.py detect`, run inside that repo.
3. Write a contract at `tickets/<T>.md` ([format](skills/build/references/ticket-contract.md)), then run `/build <T>`.

## Changing the plugin

Run the selftest after every change:

```bash
python3 selftest.py
```

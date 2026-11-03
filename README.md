# harness

A Claude Code plugin that turns one ticket into one worktree and one proven draft PR. The run is goal-first, and every rule is a script that exits non-zero when broken. It's distilled from the three blueprint documents in this folder. Vocabulary is in [CONTEXT.md](CONTEXT.md), and decisions are in [docs/adr/](docs/adr/).

## What's here (v0.1, build-order step 1)

| Piece | Path |
|---|---|
| `/build <T>`: the goal-first run | `skills/build/SKILL.md` |
| `/build-cleanup <T>`: after merge | `skills/build-cleanup/SKILL.md` |
| Run-state and checkers (`init`, `lane`, `clarify`, `prove`, `verify-index`, `review`, `pr`, `done`, …) | `skills/build/scripts/harness.py` |
| Reviewer agents: plan (Opus), code (Opus), fresh-eyes (Sonnet) | `agents/` |
| Guard hook: secrets, shell hygiene, draft-only, main-tree edits | `hooks/` |

Planned next, in order: generic adapter → `/harness-init` → iOS adapter → `/hub` → spec pipeline → retro and scorecard.

## Try it in a repo

1. Load the plugin for a session:
   ```bash
   claude --plugin-dir /Users/jale/Documents/autopilot
   ```
2. Until `/harness-init` exists, copy [templates/config.toml](templates/config.toml) into the target repo as `.harness/config.toml` and fill in `[commands]`.
3. Write a contract at `tickets/<T>.md` ([format](skills/build/references/ticket-contract.md)), then run `/build <T>`.

## Changing the plugin

Run the selftest after every change:

```bash
python3 selftest.py
```

# harness

A Claude Code plugin that turns one ticket into one worktree and one proven draft PR. The run is goal-first, and every rule is a script that exits non-zero when broken. It's distilled from the three blueprint documents in this folder. Vocabulary is in [CONTEXT.md](CONTEXT.md), and decisions are in [docs/adr/](docs/adr/).

## What's here (v0.6, build-order steps 1–6)

| Piece | Path |
|---|---|
| `/build <T>`: the goal-first run | `skills/build/SKILL.md` |
| `/build-cleanup <T>`: after merge | `skills/build-cleanup/SKILL.md` |
| `/harness-init`: bootstrap a repo (config, secret deny rules, excludes, review checks, doctor, backup) | `skills/harness-init/SKILL.md` |
| Run-state and checkers (`init`, `lane`, `clarify`, `prove`, `verify-index`, `review`, `pr`, `done`, …) | `skills/build/scripts/harness.py` |
| `/hub`: optional planning repo for multi-repo projects (registry, answer, investigate, clarify) | `skills/hub/SKILL.md`, `skills/hub/scripts/hub.py` |
| `/hub` spec pipeline: feature → cold-read ticket contracts, gated by `spec-check` | [references/spec.md](skills/hub/references/spec.md), `skills/hub/scripts/spec.py` |
| Agents: plan, code and design reviewers and repo-reader (Opus); fresh-eyes reviewer, ui-probe, lookup, cold-reader, sweeper and figma-cataloger (Sonnet) | `agents/` |
| Guard hook: secrets, shell hygiene, draft-only, main-tree edits, iOS tap guard | `hooks/` |
| Generic adapter: detects typecheck/lint/test commands and test counts (node, python, go, rust, swift, make) | `skills/build/scripts/adapters/generic.py` |
| iOS adapter: Xcode detection, one simulator per run, mock backend, tx arming, design-review and PR-media gates | `skills/build/scripts/adapters/ios.py`, [references/ios.md](skills/build/references/ios.md) |

Planned next: retro and scorecard.

## Try it in a repo

1. Load the plugin for a session:
   ```bash
   claude --plugin-dir /Users/jale/Documents/autopilot
   ```
2. In the target repo's main checkout, run `/harness-init`. It detects commands, asks whether the repo is team or solo, whether it moves money, and for past bugs, then writes `.harness/` and passes `doctor --full`.
3. For a project that spans several repos, make a hub: `/hub init ~/projects/<name>-hub`, then register each repo with `hub.py repo add`. This links each repo's runs to the hub.
4. Write a contract at `tickets/<T>.md` ([format](skills/build/references/ticket-contract.md)), then run `/build <T>`.

## Changing the plugin

Run the selftest after every change:

```bash
python3 selftest.py
```

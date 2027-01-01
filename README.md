# harness

A Claude Code plugin that turns one ticket into one worktree and one proven draft PR. The run is goal-first, and every rule is a script that exits non-zero when broken. It's distilled from the three blueprint documents in this folder. Vocabulary is in [CONTEXT.md](CONTEXT.md), and decisions are in [docs/adr/](docs/adr/).

## What's here (v0.7, build-order steps 1–7)

| Piece | Path |
|---|---|
| `/harness:build <T>`: the goal-first run | `skills/build/SKILL.md` |
| `/harness:build --investigate <T>`: from a production Incident to a Diagnosis, an owner gate, then the same run | `skills/build/SKILL.md` |
| `/harness:build-cleanup <T>`: after merge | `skills/build-cleanup/SKILL.md` |
| `/harness:harness-init`: bootstrap a repo (config, secret deny rules, excludes, review checks, doctor, backup) | `skills/harness-init/SKILL.md` |
| Run-state and checkers (`init`, `lane`, `clarify`, `prove`, `verify-index`, `review`, `pr`, `done`, …) | `skills/build/scripts/harness.py` |
| Reviewer score: `harness eval` runs the code, fresh-eyes or security reviewer on every case, or on one, and asks before it spends tokens (`--yes` skips the question). `harness eval check` fails when one of the three has no saved score, or an out-of-date one. Plan and design reviewers are not scored. A planted bug is easier than a real one. A full baseline is 42 reviewer runs: 14 cases for each of the three | `skills/build/scripts/review_eval.py`, `evals/cases/`, `evals/scores.json` |
| `/harness:hub`: optional planning repo for multi-repo projects (registry, answer, investigate, clarify) | `skills/hub/SKILL.md`, `skills/hub/scripts/hub.py` |
| `/harness:hub` spec pipeline: feature → cold-read ticket contracts, gated by `spec-check` | [references/spec.md](skills/hub/references/spec.md), `skills/hub/scripts/spec.py` |
| `/harness:retro`: scorecards → escapes → fix ladder (code → replay-gated review check → prose), no net prose growth; core changes only proposed | `skills/retro/SKILL.md`, `skills/build/scripts/learn.py` |
| Agents: plan, code, security and design reviewers, repo-reader and critic (Opus); fresh-eyes reviewer, ui-probe, lookup, cold-reader, sweeper, figma-cataloger and tower-answer (Sonnet) | `agents/` |
| Guard hook: secrets, shell hygiene, draft-only, main-tree edits, gate files, owner verbs, pushes to the base, iOS tap guard | `hooks/` |
| Generic adapter: detects typecheck/lint/test commands and test counts (node, python, go, rust, swift, make) | `skills/build/scripts/adapters/generic.py` |
| API adapter: per-run port-ledgered local server (server+inspector pair; optional local `[api] migrate` / `seed`; coverage-map select/generate; vitest `e2e` runner; live `probe` calls with optional `--schema` / `--negatives`; secrets-cmp warn; health wait (`[api] health`, else the OpenAPI path); `.harness-dev.log` cleared on stop/shutdown/cleanup; SessionEnd shutdown / gc) + OpenAPI contract-diff (`harness api …`; `done` requires the stamped diff when OpenAPI is configured); secrets copied by script, never read | `skills/build/scripts/adapters/api.py`, [references/api.md](skills/build/references/api.md) |
| iOS adapter: Xcode detection, one simulator per run, mock backend, tx arming, design-review and PR-media gates | `skills/build/scripts/adapters/ios.py`, [references/ios.md](skills/build/references/ios.md) |
| Autopilot: Owner's-edit → draft-PR loop | `autopilot/`, `skills/autopilot/` |
| Tower: owner phone channel | `tower/` |

Later milestones — auto-merge chains, lenses, second brain, Codex adapters, the simulator slot pool, and a hub-level retro — are tracked in [docs/plans/2026-12-harness-completion.md](docs/plans/2026-12-harness-completion.md). The core already writes the interfaces they need: `--unattended`, `waiting:` state, clarify files, and scorecards.

## Install path

Load the plugin from a dedicated main worktree or an install directory, never the dev checkout. A dev checkout is a feature branch that falls behind `origin/main`, and the session then runs stale skills and hooks.

```bash
git worktree add ~/projects/autopilot-main main
claude --plugin-dir ~/projects/autopilot-main
```

An install directory is a copy of that `main` tree that you do not develop in. `doctor` prints a warning (it does not fail the run) when the loaded plugin is a git checkout off `main` or behind its last-fetched `origin/main`. The guard checks once per session, on its first tool call, and prints the same warning then. A plugin that falls behind later is reported in the next session.

## The `harness` command

This README and the harness's own messages say `harness …`. That is short for `python3 <plugin>/skills/build/scripts/harness.py …`, and nothing installs it. You type it yourself for Owner tokens, approvals and `harness verify`, so add an alias to your shell's startup file (`~/.zshrc` on a Mac), with the path the plugin loads from:

```bash
alias harness='python3 ~/projects/autopilot-main/skills/build/scripts/harness.py'
```

Open a new terminal and run it from the target repo.

## Try it in a repo

1. Load the plugin from its [install path](#install-path) (a `main` worktree or an install directory):
   ```bash
   claude --plugin-dir ~/projects/autopilot-main
   ```
2. In the target repo's main checkout, run `/harness:harness-init`. It detects commands, asks whether the repo is team or solo, whether it moves money, for past bugs, and which docs must move with which code, then writes `.harness/` and passes `doctor --full`.
3. For a project that spans several repos, make a hub: `/harness:hub init ~/projects/<name>-hub`, then register each repo with `hub.py repo add`. This links each repo's runs to the hub.
4. Write a contract at `tickets/<T>.md` ([format](skills/build/references/ticket-contract.md)), then run `/harness:build <T>`.

## Autopilot and Tower

Autopilot and Tower are present in-tree (not deferred). Verify local config with `python3 autopilot/autopilot.py check` and `python3 tower/tower.py check` before relying on live Jira, Telegram, or Slack. Autopilot has run real tickets, but not from live Jira yet: reading and moving Jira issues, and recovery after a crash, are tested on fakes only so far.

**Autopilot** (`autopilot/autopilot.py`): `check` · `run` [`--once`] [`--dry-run`] · `status` · `adopt <T>` · `reset <T>` · `extend <T>` `--tokens <n>` | `--hours <n>` · `extend --today <n>` · `start <T>` asks for one ready ticket now. State under `~/.harness/autopilot/`. Picks Owner's-edit tickets, claims them in the ledger, drives builds through tmux, and runs the Verifier on each run that claims done. It tells you once when a delivered PR goes red in CI or conflicts with its base, and sends it back to its idle run, at most twice before it is yours; that has run on fakes only, not yet live. A run that reaches its repo's `token_cap` or `hours_cap` is told to stop and waits on you; it is never killed (also on fakes only so far). A repo that sets none gets caps computed from its finished runs; `check` shows them, `0` switches one off, and `extend` raises one ticket's. Skill surface: [`/harness:autopilot`](skills/autopilot/SKILL.md).

**Verifier** (`harness verify <T>`): a run's `done` is a claim. This command checks the PR head in a fresh worktree with the check commands committed on the base, or in a team repo those in the config you approved with `harness approve-config`, runs each Proof's command again there, decides the test count, `[done] extra` and the adapter's gates again, starts its own reviewers (`$HARNESS_CLAUDE`, or `claude`), and only its pass makes the run delivered ([ADR 0007](docs/adr/0007-the-run-is-not-trusted-with-its-own-gates.md)). For a run you started by hand, run it yourself from your own terminal. A failure sends the run back to work with the findings. A base that has moved into the PR's own files, or no longer merges cleanly, is refused first, before any check or review runs. When a finding is wrong, `harness owner-token <T> dismiss <id> --note "<why>"` and then `harness verify <T> --dismiss <id>` is your answer to it. A PR that removes tests or breaks an API passes only when a contract on the base, or one you approved with `harness approve-contract <T>`, says so. The reviews use tokens; the Scorecard says what they cost. They have run in selftests with a stand-in program, and not yet live. Results are under `~/.harness/verifications/`.

**CI** (`harness ci`): `/harness:harness-init` can add a workflow that runs the Verifier's checks and Proof replay on each run's PR, with no model, key or secret, so the PR shows a check you did not start. `harness pr` then puts the replayable Proof commands into a hidden block of the PR body. Anyone who can read the PR can read them; one that looks like it holds a secret is left out. `harness verify` waits up to 30 minutes for the run, and takes its pass instead of its own checks and replay only when the PR did not change the workflow and the head, the base and the Proofs match. It still starts the reviewers itself. When a pass does not count, it says why and does the work itself. A Team repo cannot use it, because its config is not in git. It has run in selftests with a stand-in for GitHub, and not yet live.

**Owner tokens** (`harness owner-token <T> <verb> …`): a run cannot answer for you. From your own terminal, mint a token with your words, then tell the run to go on: `harness owner-token <T> go "yes, go"`. It works once, for 15 minutes, and the run cannot change what it says. It covers `go`, `redirect`, `stop`, `another-round`, `fix`, `device-result`, `waive`, `accept-retry-pass`, `clear` (a wait on you), `raise` (half as much again at a token cap, once per run), `answer` (a blocking question of a run Autopilot started), `forward-port nothing|bring` (whether a Hotfix has anything to port to the base), `lane quick`, `dismiss` and `app-notes`. `harness owner-token --help` lists the arguments. A tap in Tower, or an answer in Roci through `autopilot answer`, mints and uses one for you. `approve-config` and `approve-contract` need no token: they already run only outside an agent session.

**Tower** (`tower/tower.py`): `run` [`--once`] [`--shadow`] · `check` · `cost` · `rules`. State under `~/.harness/tower/`. **Shadow is the default** — log would-sends for a week, run `tower.py cost` (quiet Haiku check / Haiku draft / Sonnet reply, compare to Claude usage), then set `shadow = false` and `live_reviewed = true` for real Telegram. A blocked notice carries a button when a tap can answer it: one more Review round, or clear the wait. Autopilot then tells the run to go on. One Tower runs at a time (a second exits 2), and taps count only from you, in a private chat with the bot. Send-gated Slack post is the only outward write ([ADR 0003](docs/adr/0003-tower-first-outward-slack-write.md)). Details: [docs/tower-shadow-and-live.md](docs/tower-shadow-and-live.md).

## Changing the plugin

CI runs the selftest on every pull request and every push to `main`. Run it locally after every change too:

```bash
python3 selftest.py            # one process, in order
python3 selftest.py --jobs 4   # one process per test file, and the slowest tests
```

CI runs the same files on three machines (`--jobs 4 --shard K/3`). Its `selftest` check passes only when every shard passed and their reports together hold every test file once. A new test file needs no change there: `selftest.py` finds the files and splits them.

A set-up step that many tests share can be marked `@remembered` (`tests/support.py`): in one test process it runs once for the same files, environment, arguments, and attributes of the test and its class, and after that its result is copied.

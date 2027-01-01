# Autopilot / harness — repository overview

Comprehensive map of this repository as of v0.7. Vocabulary lives in [CONTEXT.md](../CONTEXT.md). Architecture decisions live in [docs/adr/](adr/). Source blueprints: [agent-harness-blueprint.md](../agent-harness-blueprint.md), [api-harness-deep-dive.md](../api-harness-deep-dive.md), [ios-harness-deep-dive.md](../ios-harness-deep-dive.md).

## 1. Purpose and goals

**What it is.** A Claude Code plugin named `harness` that turns **one ticket** into **one git worktree** and **one proven draft PR**. The run is **goal-first**: finished only when a machine checker (`harness done`) exits 0. Rules that matter are scripts that exit non-zero when broken — not prose the model can ignore.

**What it is not.** It is not a zero-human company, not a multi-agent orchestrator for its own sake, and not a merge bot. Delivery stops at a **draft** PR. Marking ready, merging, and choosing reviewers stay with the owner. Hooks refuse those actions.

**Design bets (ADRs).**

- [ADR 0001](adr/0001-shared-core-plus-generated-stack-adapter.md): shared core skills in the plugin + a **generated stack adapter** per repo (build/test/proof hooks), not a per-repo copy of the whole harness.
- [ADR 0002](adr/0002-goal-first-runs-over-staged-pipeline.md): goal-first runs (north-style) over a staged PLAN→BATCH→REVIEW→VERIFY→SHIP router; stage guarantees move into checkers and hooks.

## 2. How to install and try it

1. Load the plugin for a Claude Code session:

   ```bash
   claude --plugin-dir /path/to/autopilot
   ```

2. In the **target repo’s main checkout**, run `/harness:harness-init`. It detects commands, asks team vs solo, whether the repo moves money, past bugs, and which docs must move with which code; then writes `.harness/` and must pass `doctor --full`.

3. Multi-repo projects: `/harness:hub init ~/projects/<name>-hub`, then `hub.py repo add` for each repo so runs can link to the hub.

4. Write a ticket contract at `tickets/<T>.md` ([format](../skills/build/references/ticket-contract.md)), then run `/harness:build <T>`.

Plugin metadata: [`.claude-plugin/plugin.json`](../.claude-plugin/plugin.json) (name `harness`; its `version` goes up with every change to the plugin).

## 3. Directory map

| Path | Role |
|---|---|
| `.claude-plugin/plugin.json` | Plugin manifest and skill list |
| `skills/build/` | Goal-first build skill + `scripts/harness.py` checkers |
| `skills/build/scripts/` | `harness.py` (the CLI), `core.py` (the library every other module imports), `verify_index.py`, `pull_request.py`, `bootstrap.py`, `learn.py`, `token_use.py`, `trigger.py`, `tracker.py` (the Jira client), `keychain.py` (shared by Autopilot and Tower), adapters |
| `skills/build/scripts/adapters/` | The registry (`__init__.py`), the hooks an adapter may give (`protocol.py`), and `generic.py`, `api.py`, `ios.py`, `ios_guard.py`, `ios_mock.py` |
| `skills/build/references/` | What only some runs need: investigate, starting, reviews, proving, delivering, the owner's answers, after the PR; plus the ticket contract, run files, and the iOS and API rules |
| `skills/build-cleanup/` | Post-merge cleanup |
| `skills/harness-init/` | Bootstrap `.harness/` in a target repo |
| `skills/hub/` | Optional planning hub: `hub.py` (the CLI), `hub_tasks.py` (registry, task folders, decisions), `spec.py` (spec pipeline) |
| `skills/retro/` | Scorecards → escapes → fix ladder |
| `skills/autopilot/` | Skill surface for the Autopilot loop |
| `agents/` | Subagents (reviewers, probes, hub helpers) |
| `hooks/` | `hooks.json` runs `guard.py` Pre/PostToolUse; its rules are in `guard_rules.py`, and those of one stack in its adapter |
| `autopilot/` | Autopilot loop (`autopilot.py`, `terminal.py`, `selftest.py`) |
| `tower/` | Owner channel (`tower.py`, `selftest.py`) |
| `tests/` | Plugin unit/integration tests; `fixtures/tickets/` for Owner's-edit checks |
| `docs/adr/` | Architecture decision records |
| `docs/plans/` | Longer plans (e.g. autopilot and tower) |
| `templates/` | Env helpers (e.g. `dev-env.sh`) and the CI workflow `bootstrap --ci` writes (`harness-verify.yml`) |
| `selftest.py` | Plugin selftest entrypoint |
| `CONTEXT.md` | Canonical vocabulary |
| `*.md` at root | Blueprint / deep-dive source docs |

## 4. Core run flow

Skill: [`/harness:build`](../skills/build/SKILL.md). `harness` means `python3 …/skills/build/scripts/harness.py`.

1. **Start** — `harness init <T>` → own worktree (`ROOT`), run folder, `NEW` or `RESUME`.
2. **Read** — contract, repo guides, `.harness/review-checks.md`, iOS rules when `adapter = "ios"`.
3. **Lane** — `harness lane` picks **quick** vs **full** from consequence categories (auth, value-transfer, etc.), not model judgment.
4. **Intent** — `task/<T>/intent.md`: one acceptance item → one proof method. Full lane: plan-reviewer before code.
5. **Questions** — blocking forks → `harness clarify` (or ask owner when attended). Unattended never opens a dialog. In a run Autopilot started a blocking one waits on the owner, and only their Owner token or `autopilot answer` closes it.
6. **Build** — edit only under `ROOT`; small commits; `harness tripwire` before commit.
7. **Review** — cold reviewers (author never reviews itself); record via `harness review`.
8. **Verify** — `harness checks`, per-item `harness prove`, `harness verify-index`. Known-red on base must be disclosed.
9. **Deliver** — draft PR via `harness pr`, `handoff.md`, then `harness done` until exit 0. That is a claim: `harness verify`, started outside the run, checks the PR head, replays each Proof there, decides the test count and the other done gates again, dispatches its own reviewers and decides delivery. A failure sends the run back, as a Review round. Both refuse a stale base; that return counts as no round.

After merge: `/harness:build-cleanup <T>`. Owner feedback and post-PR fixes: `harness owner <T> …`, with an Owner token for a verb that opens a gate (see learning commands below) and the `/harness:build --fix` path in the build skill.

### 4.1 `harness.py` commands (single entrypoint)

All build checkers live on one CLI (`skills/build/scripts/harness.py`). Exit codes: **0** ok · **1** rule failed · **2** usage · **3** waiting (clarify / owner), or an owner's answer that came too late.

| Command | Role |
|---|---|
| `init` | Create or resume worktree + run folder (`--unattended`, `--hub`, `--contract`, `--adhoc`) |
| `state` / `note` | Read/write `state.yaml`; `state --json` for watchers |
| `wait` | Park on owner, clarify, or clear waiting (exit 3 while blocked) |
| `lane` | Quick vs full from consequence categories |
| `intent` | Check `intent.md`: 2–6 items, one method each, Risk areas |
| `clarify` | Park or list blocking hub/build questions |
| `tripwire` | Snapshot/check main checkout for stray edits |
| `checks` / `detect` | Run adapter typecheck/lint/test; suggest commands from manifests |
| `prove` / `verify-index` | Record per-item proofs; render verify index |
| `review` | Record, resolve, or check reviewer findings |
| `handoff-check` | Validate `handoff.md` |
| `risk` | Print the PR's `## Risk` section: Review depth, undo, size |
| `pr` / `done` | Draft PR + final done gate. `done` is the run's claim |
| `verify` | Outside the run: check the PR head and decide delivery (`verifier.py`) |
| `ci` | In GitHub Actions: the part of `verify` that needs no model |
| `owner-token` | Outside the run: let one owner verb be applied once |
| `approve-config` / `approve-contract` | Outside the run: sign the config or contract the Verifier reads |
| `diagnosis` / `probe` / `forward-port` | An investigate run's Diagnosis, production reads and second PR, or the owner's choice that there is nothing to port |
| `try` / `bisect` | An investigate run's further ways to reproduce the Incident, and the first bad commit (`ladder.py`) |
| `cleanup` | Post-merge worktree/branch removal |
| `inspect` / `bootstrap` / `doctor` / `backup` / `restore` | Per-repo harness setup (`harness-init`) |
| `owner` / `task-status` / `scorecard` / `scoreboard` / `retro` / `rc` | The owner's answers and feedback, and the learning loop (`learn.py`; where a run's tokens went, and the scoreboard's blocks about it: `token_use.py`) |
| `eval` | Score a reviewer on planted bugs; `eval check` needs no model |
| `api …` | Per-run port-ledgered dev server (server+inspector pair; optional local migrate; optional e2e seed; coverage-map select/generate; vitest e2e runner; live `probe` calls with optional `--schema` / `--negatives`; secrets-cmp warn; health wait (`[api] health`, else the OpenAPI path); `.harness-dev.log` cleared on stop/shutdown/cleanup; SessionEnd shutdown / gc) + OpenAPI contract-diff, required by `done` when OpenAPI is configured (`adapters/api.py`) |
| `ios …` | Simulator, mock backend, tx arming, design/media gates (`adapters/ios.py`) |

### 4.2 Hub CLI (`hub.py`)

When a project uses a planning hub: `init`, `repo` (registry), `find` / `new` / `state` / `journal`, `pull`, `clarify`, `decision`, `check`. Spec work goes through `spec.py` per [`skills/hub/references/spec.md`](../skills/hub/references/spec.md).

### 4.3 Owner's edit gate (`trigger.py`)

Autopilot and tests use `skills/build/scripts/trigger.py check`: exit 0 only when the ticket is assigned to the owner, carries the ready marker (`- agent: ready` in the Owner's notes block), and the owner made the last description edit. The same block may carry `- kind: investigate`: the Autopilot then starts no ordinary build on the ticket, and waits for `autopilot start <T> --investigate --evidence <dir>`. Fixtures under `tests/fixtures/tickets/` exercise this without live Jira.

## 5. Key concepts

See [CONTEXT.md](../CONTEXT.md) for the full glossary. Short map:

| Concept | Meaning here |
|---|---|
| **Ticket / contract** | One deliverable for one run/PR; contract holds goal, acceptance items, verify methods, scope |
| **Run / worktree** | One execution in its own worktree and run folder; disk is memory across sessions |
| **Lane** | Quick or full depth, scripted |
| **Proof** | Evidence for one acceptance item; missing → `not-verified`, never relabeled |
| **Checker / done** | Scripts exit non-zero on rule break; done = `harness done` exits 0 |
| **Hub** | Optional planning repo (specs, decisions, contracts); never builds tickets |
| **Clarify file** | Only place a run may write in the hub; parks questions |
| **Cold read** | Agent reads a contract as the builder would and lists questions only |
| **Scorecard / escape / retro** | Grade runs; turn owner-caught escapes into code → review check → prose |
| **Tap guard** | Refuses UI taps on value-moving controls unless a `tx` proof is armed |
| **Autopilot / ledger** | Loop that picks Owner’s-edit tickets; ledger claims so no double runs |
| **Tower** | Owner channel for Needs-you / clarify / PR-ready; starts nothing without a tap |

## 6. Agents and roles

Under [`agents/`](../agents/):

| Agent | Model (in `agents/*.md`) | Role |
|---|---|---|
| `plan-reviewer` | `claude-opus-5-5` | Reviews `intent.md` before implementation (full lane) |
| `code-reviewer` | `claude-opus-5-5` | Checklist review vs contract, intent, review-checks |
| `security-reviewer` | `claude-opus-5-5` | Cold review for auth, injection, secrets, unsafe input and weakened controls. Required when a Risk area is declared or a Sensitive path changed |
| `design-reviewer` | `claude-opus-5-5` | Figma vs built screens; MATCH/MISMATCH gates PR |
| `repo-reader` | `claude-opus-5-5` | Hub: answer from one repo at a pinned sha |
| `fresh-eyes-reviewer` | `claude-sonnet-5-5` | Adversarial cold review, no checklist |
| `ui-probe` | `claude-sonnet-5-5` | Drive one simulator state; leave evidence on disk |
| `lookup` | `claude-sonnet-5-5` | Settle one parked question from settled sources |
| `critic` | `claude-opus-5-5` | Hub spec: break one ticket contract from a stance passed in (`owner` or `partner`) |
| `cold-reader` | `claude-sonnet-5-5` | Hub spec: questions a builder would ask |
| `sweeper` | `claude-sonnet-5-5` | Gather linked threads/docs/PRs into facts |
| `figma-cataloger` | `claude-sonnet-5-5` | Catalog one Figma shard for specs |

## 7. Hooks and safety

[`hooks/hooks.json`](../hooks/hooks.json) runs [`hooks/guard.py`](../hooks/guard.py) on PreToolUse (and PostToolUse for MCP). Enforced ideas from the build skill and README:

- Secrets: do not open `.env*`, keys, certs; scripts copy/source them.
- Draft-only: no mark-ready / merge / reviewer picking via the agent.
- Main-tree edits refused while a run is active; work only in `ROOT`.
- Gate files (every adapter's included), the harness config, owner verbs without an Owner token, and pushes to the base refused ([`gate_guard.py`](../skills/build/scripts/gate_guard.py)). This is the cheap layer; the Verifier is the boundary (ADR 0007).
- Shell hygiene and the **tap guard** for value-moving controls ([`ios_guard.py`](../skills/build/scripts/adapters/ios_guard.py)).
- No remote deploys, migrations, or tracker/chat writes from the run.
- Stage explicit paths; no tool attribution on commits/PRs.

## 8. Adapters

Core calls stack adapters through the hooks in [`protocol.py`](../skills/build/scripts/adapters/protocol.py) ([ADR 0001](adr/0001-shared-core-plus-generated-stack-adapter.md)). A new one takes its module and a line in the registry, `adapters/__init__.py`.

| Adapter | Path | What it does |
|---|---|---|
| **Generic** | `skills/build/scripts/adapters/generic.py` | Detects typecheck / lint / test for node, python, go, rust, swift, make; test counts |
| **API** | `skills/build/scripts/adapters/api.py` ([api.md](../skills/build/references/api.md)) | Per-run port-ledgered local server (server+inspector pair; optional `[api] migrate` before boot; optional `[api] seed` for e2e fixtures; `coverage-map` tag select / `--generate` unmapped; `e2e` vitest runner with retry/junit; `probe` live calls into `verify/calls/` with optional `--schema` body validation and optional `--negatives` auth/validation companions from the diff; secrets-cmp WARN on worktree vs main drift; health wait (`[api] health`, else the OpenAPI path) after boot; boot log at `.harness-dev.log` (cleared on stop/shutdown/cleanup); SessionEnd shutdown / gc); `{port}` / `{inspector}` in `[api] server`; root secrets copied via `worktree.copy` (never Read); OpenAPI contract-diff (`--attribute` for prod-vs-main drift; `done` requires the stamped diff when OpenAPI is configured, and undeclared breaks fail) |
| **iOS** | `skills/build/scripts/adapters/ios.py` (+ `ios_mock.py`, [ios.md](../skills/build/references/ios.md)) | Xcode, one simulator per run, mock backend, tx arming, design-review and PR-media gates |

`harness-init` / bootstrap generate the per-repo half into `.harness/`.

## 9. Autopilot and Tower

Present in-tree (not only vocabulary). Machine config defaults under `~/.harness/` (override with `HARNESS_HOME`). Milestone detail: [docs/plans/2026-11-autopilot-and-tower.md](plans/2026-11-autopilot-and-tower.md).

### Autopilot

- Skill: [`/harness:autopilot`](../skills/autopilot/SKILL.md) → [`autopilot/autopilot.py`](../autopilot/autopilot.py).
- State: `~/.harness/autopilot/` — `config.toml`, `ledger.json`, `events.log`, `autopilot.lock`, optional `PAUSE`.
- CLI: `check` (config valid, each repo's run caps, and the Day ceiling or the last 14 days) · `run` [`--once`] [`--dry-run`] · `status` · `adopt <T>` · `reset <T>` · `extend <T> --tokens <n> | --hours <n>` (raise one ticket's run cap) · `extend --today <n>` (raise the Day ceiling for today) · `answer <T> --question <mark> --via <name>` (the owner's answer, from the program that carries it) · `ticket <T> --contract <file>` (read one Jira issue and write a contract).
- Picks tickets only after `trigger.check` passes; claims in the ledger before opening a terminal (`claimed` → `dispatched` → `running` ⇄ `blocked` → `delivered` → `cleaning` → `cleaned`; hand-started runs become `adopted`). A delivered PR that goes red in CI or conflicts with its base is `blocked` until it is green again (PR watch), and goes back to its idle run with `--ci`, at most twice. A run that reaches its repo's `token_cap` or `hours_cap`, set or computed from Scorecards, is told to stop and is `blocked` until the owner answers (Run cap). At 70% of its token cap (`warn_at`) it is told once in its window, and goes on. With `[day] token_ceiling` set, the Ledger also keeps what all runs and the Verifier's reviews used per local day ([`autopilot/day_use.py`](../autopilot/day_use.py)), and at that Day ceiling a pass picks up nothing more by itself until the day ends, while all that is under way and a `start` of the owner's go on ([ADR 0010](adr/0010-the-day-ceiling-gates-what-starts.md)).
- Drives builds through [`autopilot/terminal.py`](../autopilot/terminal.py) (tmux first: one window per ticket id). Never writes into a run folder or decides product questions; one Jira write per ticket (the move to “In Progress”).

### Tower

- [`tower/tower.py`](../tower/tower.py): `run` [`--once`] [`--shadow`] · `check` · `cost` · `rules list|add|remove`.
- State: `~/.harness/tower/` — `config.toml`, append-only `rules.toml`, `seen.log`, `shadow.log`, `cost.log`, `drafts/`, `run_asks/`, `slack_pulled_at`.
- Reads the Autopilot ledger (never writes it); applies **Tower rules** (`mute_repo`, `mute_channel`, `mute_keyword`) before notifying. Needs-you events are never muted.
- **Shadow is the default.** Survivors append to `shadow.log`; Haiku/Sonnet paths append kind-separated estimates to `cost.log`. After ≥1 week, `tower.py cost` reviews span + write-up rates (~$0.004 quiet Slack check / Haiku draft, ~$0.05 Sonnet reply). Live Telegram needs both `shadow = false` and `live_reviewed = true`. Ops: [docs/tower-shadow-and-live.md](tower-shadow-and-live.md).
- Slack `"my work"` notices carry a drafted reply with **Send** / **Don't send** (plus Run). Only a Send tap posts to Slack — the only outward write ([ADR 0003](adr/0003-tower-first-outward-slack-write.md)); Don't send drops the draft. Builds still need an Owner's edit.

Verify against `autopilot check` / `tower check` and local `~/.harness/` config before relying on external integrations (e.g. live Jira, Telegram after the shadow-week review).

## 10. Changing the plugin

After every change:

```bash
python3 selftest.py
```

[`selftest.py`](../selftest.py) discovers `tests/` (harness, hub, iOS adapter, guard, bootstrap, spec, learn, trigger fixtures, etc.) and loads `autopilot/selftest.py` and `tower/selftest.py` by path so names do not collide. CI splits the same files over three machines with `--shard K/N`, and `--total` checks that none was left out. Run the full suite after plugin edits; component-only checks can target individual modules under `tests/`.

## 11. Deferred by design

From the README (core already exposes interfaces via `--unattended`, `waiting:` state, clarify files, scorecards). Autopilot and Tower are present — see §9.

- Auto-merge **chains**
- Lenses (security, privacy, analytics)
- Second brain
- Codex adapters
- Simulator slot pool
- Hub-level retro

## 12. Related reading

| Doc | Use when |
|---|---|
| [README.md](../README.md) | Short “what’s here” and try steps |
| [CONTEXT.md](../CONTEXT.md) | Exact term meanings |
| [docs/adr/](adr/) | Why core + adapter, why goal-first |
| [skills/build/SKILL.md](../skills/build/SKILL.md) | Full build route and hard limits |
| [skills/hub/SKILL.md](../skills/hub/SKILL.md) | Multi-repo planning |
| [skills/retro/SKILL.md](../skills/retro/SKILL.md) | Learning loop |
| [docs/plans/2026-11-autopilot-and-tower.md](plans/2026-11-autopilot-and-tower.md) | Autopilot/Tower milestones and settled decisions |
| [docs/tmux-agent-environment-test-guide.md](tmux-agent-environment-test-guide.md) | Manual checks for tmux-backed agent terminals |
| [skills/hub/references/spec.md](../skills/hub/references/spec.md) | Hub spec → cold-read ticket contracts |
| Root blueprint / deep-dive markdown | Historical source designs this plugin distills |

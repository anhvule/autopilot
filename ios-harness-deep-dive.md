# Deep dive: the iOS build harness (staged `build-ios` + goal-first `north-ios`)

> Companion to `agent-harness-blueprint.md` (§6.2). That doc is the overview. This one is the
> full structure, stack, setup and flow, so an agent can rebuild it for another iOS app. Names
> are generic: the staged harness is `build-ios`, the goal-first variant is `north-ios`, and the
> planning hub is "mc". Bundle ids, org names, hosts, UDIDs, wallet data, keys and people have
> been removed. Tool and framework names are real.
>
> Two harnesses share one toolbox:
> - **build-ios**: a staged pipeline (router → PLAN → BATCH → REVIEW → VERIFY → SHIP). Mature,
>   about 270 recorded runs, protocol v7.
> - **north-ios**: one goal-first skill that reuses build-ios's scripts and agents, with "done"
>   defined by a checker script. It is newer and lighter; try it with strong models.

---

## 1. What the harness needs from your iOS repo

The harness is stack-agnostic. Your app's architecture, DI, persistence and module layout don't
matter to it. It needs these hooks into the repo, and nothing else:

| Need | Why | Example shape |
|---|---|---|
| A build command for a simulator | build once per batch, fingerprinted | `xcodebuild` (or any second backend you trust locally) wrapped by `build.sh` |
| A test command that can select tests | `unit` proofs, journeys | an `.xctestplan` + `-only-testing:` |
| A formatter and a linter with a hook | catches style before review | a PostToolUse lint-on-edit hook + a Stop hook |
| Ways to reach app states | `sim` and `mock` proofs | DEBUG launch-argument mocks, local feature-flag overrides, deep links, a base-URL override so the app can talk to the harness mock server |
| Accessibility identifiers on key controls | the UI driver and the tap guard read the accessibility tree | stable ids on leaves, never on containers (a container id hides its children's ids) |
| Nav docs per app area | the UI driver reads them before driving | `docs/navigation-<area>.md`: screens, selectors, deep links. An agent that finds a stale selector fixes the doc in the same step |
| A design-system notes file | the reviewers and the Figma investigator check against it | tokens, components, known runtime traps of your own design system |
| Repo guide files | every agent reads them first | `CLAUDE.md` / `AGENTS.md` with build commands, conventions, generated files that must not be hand-edited |
| Git-ignored build inputs, by copy | worktrees need them; the model must never read them | a developer config with keys, a test-wallet/test-account env file |
| Team CI checks you can run locally | the harness runs the same checks before push | a diff checker + a PR title/body checker |

---

## 2. File tree

### 2.1 What is local and what is team-tracked

**Local only,** hidden in `.git/info/exclude`:

```
local/  .worktreeinclude  .harness-*
.claude/skills/build-ios*/  .claude/agents/build-ios-*.md  .claude/scripts/build-ios-*
.claude/build-ios-harness/  .claude/worktrees/
/.agents/  /.codex/  /AGENTS.override.md  /ios/AGENTS.override.md
<perf and UI-test suites the harness owns>
```

`task/` and `*.local.*` are ignored by the team `.gitignore`.

**Team-tracked, alongside the harness:** `.claude/settings.json`, `.claude/hooks/`,
`.claude/bin/` (a team CLI), some scripts and skills, and a harness-eval framework.

### 2.2 Tree

```
.claude/
  settings.json                  # TEAM: attribution off, secret deny-list, team hooks (§3)
  settings.local.json            # PERSONAL: harness hooks (router/agent/tap/context guards…)
  build-ios-harness/             # harness "memory" + config
    README.md                    # current flow, files, scripts, safety
    HARNESS-STATE.md             # moving state, newest first (not loaded at runtime)
    CHANGELOG.md                 # every harness change (not loaded)
    config.md                    # router core: repo identity, standing flags, run artifacts, reference index
    conventions.md               # 22 numbered rules (git, code, workflow, output, economics)
    conventions-notes.md         # the "why" for each rule; read only when a rule is challenged
    review-checks.md             # learned reviewer checklist RC-n by trigger section + noise rules
    review-checks-provenance.md  # where each RC came from; never read during review
    config/
      protocol.md                # host-neutral: autonomy/decision table, lanes, phases, acceptance, review, delivery, retro
      dispatch.md                # units, loading table, batching, step limit, the envelope
      build.md                   # build backends, run roots, lint/format/strings, git
      review.md                  # reviewer independence, reviews by lane, triage, what a fix owes
      sim-and-ui.md              # driving rules, MCP setup, sim lifecycle, test-wallet seed, shell safety
      verify-recipes.md          # reachability ladder, OTP login, launch time, recipe table
      mocks.md                   # mock backend workflow + `mock` proof method
      design-system.md           # tokens, traps, icons
      metrics-and-amendments.md  # scorecard, grade, outcome metrics, retro budget
      economics.md               # model pins, effort, cache TTL, cost levers
      environment.md             # Xcode pin, the owner's manual-test sim (never touch), tracker facts
      device-prep.yaml           # one-time plist flags + feature flags + appearance applied before boot
      pricing.json               # list-price table for cost estimates
    mock/                        # Node mock backend: server.ts, packs under backends/<name>/
    mobilebuildmcp/              # intentionally EMPTY cwd for the MCP server
    metrics/                     # runs.jsonl, retro-batches.jsonl, retro-watch.jsonl, changes.jsonl, weight.jsonl
    notes/  retired/  AUDIT-*.md  PROPOSAL-*.md   # history, never loaded
    toolchain.local.json         # {device, runtime} sim pin (per machine)
    build-backend.local          # which build backend this machine uses (optional second backend)
    slots.ledger  slots.lock  sims.ledger  sims.events  sim-state/  boots/  run-owners/   # runtime bookkeeping
  skills/
    build-ios/                   # ROUTER: SKILL.md + AMENDMENTS.md + references/
                                 #   {new-run, dispatch-router, delivery, mc-link, fix-mode, failure-routing, cleanup}.md
    build-ios-plan/  -work/  -verify/  -quick/  -fix/  -ship/  -retro/
    build-ios-status/  -cleanup/  -worktree/  -ota/  -perf/  -figma-rules/
    north-ios/                   # goal-first sibling: SKILL.md + references/{run-files, mc-link, cleanup}.md
  agents/build-ios-*.md (+ *.amendments.md)   # §6
  scripts/build-ios-*  north-ios-*.py  + fixtures/   # ~50 scripts, each with a selftest or fixture test
  north-ios/                     # CHANGELOG, metrics/runs.jsonl, apple-skills/ (5 Apple Xcode agent skills)
.agents/skills/build-ios*/       # Codex adapters (thin; read the Claude skill by path)
.codex/                          # Codex config, agents/*.toml, pinned MCP tool install
task/<T>/                        # per-run state (task/_archive/ after cleanup)
.worktrees/slot-NN/              # fixed warm worktrees (pool of up to 20)
```

---

## 3. Settings, hooks, statusline

### 3.1 Team `settings.json` (tracked)

- **Attribution off:** `attribution.commit=""`, `attribution.pr=""`, `sessionUrl=false`,
  `includeCoAuthoredBy=false`.
- **`permissions.deny`:** Read, Edit and Grep (plus Bash substrings) on:
  - the developer config file that holds app keys;
  - the built `Info.plist` (it carries the keys);
  - signing keys and keystores, and tools that unpack built binaries;
  - the MCP tool that prints build settings, because it would print the keys.

  A script keeps nested deny-lists in sync.
- **Team hooks:**

| Event | Hook | Guards |
|---|---|---|
| PreToolUse Bash | `guard_bash.py` | blocks force-push, push to main, tool attribution in commits or PR bodies, raw device taps; notes on blanket staging and missing PR visuals |
| PreToolUse tracker create | `tracker_defaults.py` | fills team, project, label, title prefix |
| PostToolUse Edit/Write/Bash | `swiftlint_edited.py` | `swiftlint --fix` + lint on changed Swift; exit 2 with errors on changed lines |
| Stop | `swiftlint_turn_end.py` | lints everything written this turn; blocks the stop once on an error |
| Stop | `turn_end.py` | team `check --turn`; names leftover background shells |
| UserPromptSubmit | `release_skills.py` | routes hotfix and cherry-pick prompts to their skills |

### 3.2 Personal `settings.local.json` (the harness wiring)

| Event | Hook | What it does |
|---|---|---|
| SessionStart | `slot-debt.sh --start` | prints finished runs still holding slots |
| SessionEnd | `ensure-sim.sh --shutdown` | **scoped** shutdown of this session's sims only |
| SessionEnd | `slot-debt.sh --end` | the same debt report |
| WorktreeRemove | `ensure-sim.sh --gc` | deletes a removed worktree's simulator |
| PreToolUse Bash\|Read | **`router-guard.sh`** | only in a router session (`/build-ios` found in the first 400 KB of the transcript; subagents exempt). Denies `git diff` beyond `--name-only/--stat/--quiet`, reads of `task/<T>/{reports,logs,verify}/` (a few files allowed), any image, and any `tasks/<id>.output`. Exit 2 + JSON = deny; it fails open on its own error |
| PreToolUse Agent\|Task | **`agent-guard.py`** | refuses `run_in_background: true` on any `build-ios-*` launch (or any launch from inside one); writes `false` when missing |
| PreToolUse Bash + simulator MCP tools | **`tap-guard.py hook`** (45s timeout) | the value-tap guard (§7.6) |
| PostToolUse (all) | **`context-guard.py hook`** | once a stage agent passes ~200k input tokens, tells it to finish the step and return PARTIAL |

Plus `permissions.additionalDirectories` → the hub's `tasks/` (to read specs), and an env var
that turns off team upkeep chatter.

### 3.3 User level

- `no-inline-shell.py` (PreToolUse Bash) blocks `bash -c '…'`, `rm $UNGUARDED/*` and relative
  `rm dir/*`. These prompt even in bypass mode and stall unattended runs.
- `~/.zshrc`: `setopt NO_NOMATCH NO_EQUALS` when `$CLAUDECODE` is set. Unquoted globs and
  `=word` caused 28–37 aborted commands per run.

### 3.4 Statusline

Deliberately **none**: a custom statusline does not render in the desktop app.
`/build-ios-status` and `/build-ios-worktree` give run visibility instead.

---

## 4. Entry, flags, lanes

```
/build-ios <ticket-or-context> [--mc <slug>[,<slug>]] [--adhoc <slug>] [--quick|--full] [--base <ref>]
           [--no-worktree] [--auto-plan] [--auto-push] [--one-step] [--unattended]
```

- **Ticket gate:** extract the ticket id from text or a tracker URL. None and no `--adhoc` →
  stop and ask for a ticket. Tickets for other platforms → "iOS-only harness", stop.
- **Standing flags** (`config.md`): `auto_approve_plans: true`, `auto_push: true`,
  `auto_merge: false` (inert; nothing merges).
  - Precedence: the current user instruction > persisted run overrides > config.
  - The effective flags travel as an `AUTHORIZATION` line in every dispatch.

**Other commands:**

| Command | Does |
|---|---|
| `/build-ios-status [T]` | read-only progress of all runs |
| `/build-ios-cleanup [T]` | archive the run, free the slot (the **only** path that frees one) |
| `/build-ios-worktree [T\|slot-NN\|all]` | where a run lives, how to open it in Xcode |
| `/build-ios-ota [T]` | install build for the owner's phone (a private-network install page) |
| `/build-ios-perf` | simulator perf screening (XCUITest journey runner) |
| `/build-ios-retro <T> --runs …` | the 5-run retro |
| `/build-ios-fix <T> <report>` | fix round on a delivered run |

### 4.1 Lanes (picked from `inputs.md` alone, without reading code)

**Deep contracts:** transaction build/sign/submit · auth/session/KYC · persistence/migration ·
displayed money amounts · security posture.

| Lane | When |
|---|---|
| **quick** | one surface, the change fits in 3 plain sentences, no open product question, no explicit hold |
| **deep quick** | quick + `deep_contract:` set. Allowed only for displayed money, auth/KYC gating, or transaction-flow UI, within ~150 changed lines. Never for tx build/sign/submit code, persistence or security |
| **full** | everything else |

- `--full` overrides the heuristics.
- `--quick` is refused for a deep contract outside its limits.
- An explicit hold ("show me the plan first", `--one-step`) forces full, because quick has no
  plan stop.
- **Escalation:** the quick worker re-checks against the real code. A second surface, a shared
  component change, an open question, or >150 lines on a deep run → it stops editing, keeps its
  commits, writes `## Escalation` into `intent.md` and returns `ESCALATE / LANE: full / NEXT: PLAN`.
  The router re-plans without asking.

**Announce line** (one per invocation; the scorecard parses it):
`Detected: <T> · root <.worktrees/slot-NN (branch)> · lane <…> · <state> · <n/m steps> · routing to <X>`

---

## 5. Flow

### 5.1 The router model

- The main session stays in the main checkout and **writes no code, reads no diffs, opens no
  images** (enforced by the router guard).
- Each unit is **one foreground Agent call** that returns a ≤15-line envelope.
- The router chains on `DONE` and never stops a run at a stage boundary.

**Every invocation:**
1. Parse the ticket and flags.
2. Assert cwd is MAIN (`git rev-parse --git-dir` equals `--git-common-dir`).
3. **Claim a slot:** `slot.sh claim <T> <branch>` (the branch is the tracker's suggested name,
   lowercase `<team>-<n>-<slug>`).
   - Export `RUN_OWNER=<session id>`.
   - Run `slot.sh assert <T>` before every dispatch.
   - Snapshot `git status --porcelain` of main as the tripwire.
4. **Capture inputs** into `task/<T>/inputs.md` (append-only): the owner's words verbatim, the
   ticket and comments (tracker MCP), a shared chat thread if any, and Figma links (the owner's
   own links are priority). A failed MCP read stops the run; never guess.
5. **New run:** stamp the identity (`harness-version.py --yaml` → `harness_*` keys) and pick
   the lane.
6. **Reconcile:**
   - clear `waiting`;
   - parse `state.yaml` → `.bak` → plan checkboxes plus git;
   - check the branch matches;
   - a dirty ROOT means an interrupted unit, so resume it;
   - a step whose commit sha vanished flips back to `[ ]`;
   - detect an existing PR.
7. Pick the unit from the state table and dispatch.

### 5.2 Run folder

```
task/<T>/
  inputs.md          # verbatim, append-only
  intent.md          # quick lane (≤20 lines)
  plan.md            # full lane
  state.yaml  state.yaml.bak  journal.md
  packet.md          # the router's per-batch brief to the stage agent
  figma/<frame>-spec.md
  verify/review/{INDEX.md, A<n>-<slug>.png, *-a11y.json}  verify/archive/<n>/  verify/index.html
  logs/              # main-tree.snapshot, sessions.txt, build receipts/logs, tap-guard.jsonl
  reports/           # plan-review-roundN, batch-<id>-review, internal-review-roundN(+fresh-eyes),
                     # quick-review, design-review-<surface>-roundN, pr-body.md, pr-media.tsv, handoff.md
  scorecard.json
```

### 5.3 `state.yaml` (flat, bare values, script-parsed)

- **Identity and routing:** `ticket, branch, worktree, slot, base, lane, deep_contract`.
- **Phase:** `phase` (`PLAN | AWAITING_PLAN_APPROVAL | WORK | AWAITING_SHIP | FIX | DONE | ABORT`).
- **Batches:** `current_step, current_batch, batch_base,`
  `batch_checkpoint (implementing → built → reviewed → verified | complete), completed_batches`.
  **A resume trusts the checkpoint, not ticked boxes.**
- **Plan and flags:** `plan_approved, auto_approve_plans, auto_push, plan_review_rounds (cap 2), final_review: settled`.
- **Delivery:** `fix_round` (counts only rounds the owner opened), `pr`, `push_to` (continuing a
  colleague's PR), `retro (pending → collected | batch-due | done)`, `retries`.
- **Spec link:** `mc_slugs, clarify, unattended`.
- **Waiting:** `waiting, waiting_reason, waiting_since` (written only by `waiting.py`; the
  autopilot pings once per episode).
- **Harness stamp:** `harness_protocol, harness_definition, harness_host, harness_adapter, harness_started_at, harness_completed_definition, updated`.

### 5.4 Full lane

**1. PLAN** (the stage agent runs `/build-ios-plan`, effort high)
- Spawn one `figma-investigator` per frame (parallel, foreground) → `figma/<frame>-spec.md`.
- Read the code under ROOT. On a bound run, ask `mc-lookup` each spec question, plus "the
  ticket's `## Verify` section verbatim".
- Write `plan.md`:
  ```
  ## TL;DR
  ## Acceptance          A1..An (2–6), each "proof: static|unit|sim|mock|api|tx"; regression items say "catches:"
  ## Pattern and parity  the sibling screen it copies + the other platform's flow it matches
  ## Decisions           [high] / [med] / [assumed, non-blocking]
  ## Open questions · ## Sources consulted · ## Components · ## Figma
  ## Steps               ### N. title [ ]   Files · What · Verify (+ items: A1)
  ## Batches             B1 — steps 1–2 · surface · changed: … · verify: final
  ## Deferred
  ```
- `verify-index.py --plan-check` must exit 0 (item count, proof methods, item → step map,
  Pattern and parity present).
- **Plan review** always for deep contracts; skipped only for a single source-backed batch. A
  `plan-reviewer` writes `reports/plan-review-round<N>.md`. Round 2 is a **fresh** reviewer that
  checks only the round-1 blockers. Cap 2.
- With auto-approve → `plan_approved: true`, `phase: WORK`, `NEXT: BATCH`. A still-blocking
  requirement → `NEEDS_DECISION`, all questions together.

**2. BATCH** (`/build-ios-work <T> --batch Bn`, with `packet.md`: batch id, ROOT, HEAD, build
fingerprint, verbatim step bodies, binding decisions, files, triggered check ids, acceptance list,
`VERIFY:` line).

Per step:
1. Implement.
2. Format.
3. Run a cheap check (grep or a narrow unit test).
4. Retry at most 2× per failure class.
5. Commit:
   - stage explicit paths;
   - the main tree still matches the snapshot;
   - no `SCAFFOLD(` marker and no new `"-Mock…"` argument;
   - commit output goes to `logs/` (the pre-commit hook prints ~80 KB);
   - flip the step to `[x] · commit: <sha>`.

Batch close:
1. **Build once** and stage the catalog-sync output → checkpoint `built`.
2. Focused `code-reviewer MODE: BATCH` over `batch_base...HEAD`.
3. Fix P1/P2 → checkpoint `reviewed`.
4. The last batch returns `PARTIAL / NEXT: REVIEW`, so the **final review runs before verify**.

**3. REVIEW** (the router dispatches the reviewers directly)
- Round 1: `code-reviewer MODE: FINAL` (all checks) **in parallel with** `fresh-eyes-reviewer`
  (gets only ROOT, range, run dir).
- Valid P1/P2 → one `REVIEW-FIX` dispatch.
- Round 2: `MODE: DELTA`, normally the last. Round 3 only for an unresolved P1/P2 or a new
  deep-contract risk. **A P3 never opens a round.**
- → `final_review: settled`.

Why review comes first: 218 corrections came from review vs 16 from the simulator over 59 runs.
Verifying once, on the final candidate, saves whole simulator passes.

**4. VERIFY** (`/build-ios-verify`, §7) → `verify/review/INDEX.md` + `index.html` → demo
review → checkpoint `verified`.

**5. SHIP** (§9) → draft PR.

**6. Mechanical close:** `close.py <T> --pr <n>` sets `pr` and `phase: DONE`, stamps the
completed definition, writes the scorecard to the ledger, and shuts down the run's sim (it stays
warm for FIX). The router writes `reports/handoff.md`, loops `handoff-check.py` until it exits 0,
then posts it.

### 5.5 Quick lane (one `quick` agent, 120 turns, 1h cache TTL)

1. Assert the slot.
2. Write `intent.md` (Change, Why quick, Pattern, Other-platform parity, Files, Deep contract, Acceptance,
   Assumptions, Deferred). Run `--plan-check` and the escalation check.
3. Implement in small commits.
4. Ensure the sim; build and run the existing covering tests in one `test` call.
5. Prove each item on the final candidate. It drives the sim itself (≤5 inline screenshots per
   run). **No value-moving taps: a quick intent cannot list a `tx` item.**
6. Write INDEX.md → render → demo review.
7. One `code-reviewer MODE: QUICK` (deep quick: FINAL + fresh-eyes + DELTA). Fix P1/P2 once;
   re-prove only the affected items.
8. Check the build fingerprint says `REUSABLE-PASS` (the shipped tree is the built tree), then
   run `/build-ios-ship`.

Targets: quick ≤30 min (deep quick ≤45); full with ≤3 steps ≤2 h.

### 5.6 FIX (a problem the owner reports after the PR)

The report is journaled as `correction --origin owner`.
- **Quick runs:** append `## Fix round N` to `intent.md` and re-dispatch QUICK.
- **Full runs:** a FIX stage investigates by symptom:
  - on screen → `ui-probe`;
  - logic → an Explore agent on a mid model;
  - build doubt → `build-verifier`.

  It writes `## Fix round N` steps `F<N>.x`, adds the fixed scenario as a new `A<n>`, then runs
  BATCH → REVIEW → SHIP (same PR) and refreshes the scorecard.

### 5.7 Gates and failure routing

**Human gates (only these):** an unanswered blocking requirement with no safe default, an explicit
hold, an auth/permission/capability blocker, an unsafe operation, or a defect still open at the
retry cap. Only the router asks, in ≤2 plain lines.

**Automatic:** plan approval, push, next stage, review caps, internal choices.

| Failure class | Route / cap |
|---|---|
| `BUILD_FAIL` / `TEST_FAIL` | fix in the same step, cap 2 |
| `LINT` | auto-fix, no cap |
| `UI_MISMATCH` | fix, 3 vision rounds |
| `SPEC_SUSPECT` | re-extract the Figma frame, cap 1 |
| `PLAN_DEFECT` | back to PLAN |
| `REQ_GAP` | resolve internally or one batched question |
| `ENV_FLAKY` | retry once free |
| `ENV_BLOCKED` | stop that operation only |
| `RUNTIME_BROKEN` | treat as a functional bug, cap 2 |
| `UNVERIFIABLE` | `not verified: <reason>`, continue |
| agent stall | re-spawn once |

### 5.8 Envelope (every unit returns this)

```
RESULT: DONE | PARTIAL | NEEDS_DECISION | ESCALATE | BLOCKED | FAILED
PHASE: … · LANE: … · PR: <n>
SUMMARY: ≤3 lines
ARTIFACTS: paths
NEXT: QUICK|PLAN|BATCH|REVIEW|REVIEW-FIX|SHIP|FIX|RETRO|none
(DECISION: QUESTION / OPTIONS / WHY   — only with NEEDS_DECISION)
```

### 5.9 Journal

Written only through `journal.py <T> <type> [--stage S] [--origin who] "<text>"`, as
`- <ts> · [<STAGE> · ]<type> · <text>`. Types: `route`, `gate`, `decision`, `correction` (needs
`--origin`), `verdict`, `verify-step`, `note`, `escalated`.

---

## 6. Agents

| Agent | Model | Effort | maxTurns | Tools | Role |
|---|---|---|---|---|---|
| stage | inherit | medium | 110 | Read, Write, Edit, Bash, Grep, Glob, Skill, Agent, TaskStop, Monitor, ToolSearch, WebFetch; **1h cache** | runs one unit (PLAN, BATCH, REVIEW-FIX, SHIP, FIX, RETRO) through its skill; returns the envelope; returns PARTIAL at the step limit or ~200k context |
| quick | inherit | medium | 120 | stage tools + 16 simulator UI tools; 1h cache | the whole quick lane; can escalate |
| code-reviewer | strongest | high | 60 | Read, Grep, Glob, Bash (read-only), Write | modes QUICK / BATCH / FINAL / DELTA; writes the report incrementally |
| fresh-eyes-reviewer | strongest | medium | 60 | same | cold adversarial review; **forbidden** to read the plan, ticket, journal, specs or checklist; must narrate a concrete failing sequence per finding |
| plan-reviewer | strongest | medium | 60 | Read, Glob, Grep, Bash, Write | "what would make a competent newcomer build or prove this wrong?" → Blockers / Suggestions / Nits |
| figma-investigator | strongest | medium | 60 | read tools + Figma design-context, screenshot, metadata, variables, code-connect, design-system search, assets | one frame → delta-spec vs current UI code |
| design-reviewer | mid | medium | 40 | read tools + Figma screenshot, metadata, variables | screenshot + a11y geometry vs spec rows → `MATCH \| DISCREPANCIES(n)` (`fidelity-break \| notable \| nit`) |
| ui-probe | mid | medium | 100 | read/write + the simulator UI tools | drives the sim: item drive, repro, transaction, sign-in, spot check. Notes file with `END:`, image budget 50, replies ≤20 lines of **text only** |
| demo-reviewer | mid | medium | 30 | read tools | reads the verify page "as the owner will" → `PASS \| FIX(n)` |
| build-verifier | mid | medium | — | Bash, read tools | only for a failed build whose excerpt doesn't explain it; ≤60-line excerpt + class + confidence |
| mc-lookup | mid | medium | 25 | read tools | one spec question → `ANSWER` + `source:` or `NOT-COVERED` |
| perf-analyst | mid | medium | — | read tools | judges one perf run |

**Cost rules:**
- The stage and quick agents stay **unpinned** on purpose: the lever is a smaller context, not a
  cheaper model.
- Only those two get the 1h cache TTL. Helpers use the 5-minute default, whose cache write costs
  1.25× input instead of 2×.
- Built-in Explore and general-purpose helpers always get an explicit `model:` (mid by default,
  cheapest for pure file-finding).
- **Effort history:** first "very high" everywhere, then high, then medium everywhere except the
  code reviewer and planner (session limits filled too fast).

---

## 7. Proof and verification

### 7.1 Proof kinds and rules

| Kind | Meaning |
|---|---|
| `static` | grep or type check |
| `unit` | a named test |
| `sim` | a simulator state (a Figma item adds a design review against the frame) |
| `mock` | a sim state against a mock-backend scenario |
| `api` | a recorded request/response |
| `tx` | a real transaction on a designated **test wallet** (deep contracts only) |

- 2–6 items per run. Use the cheapest proof that really proves the item.
- A proof must separate the change from look-alike causes (an app-wide poll, a retry).
- A proof on a different OS, device or build is **not verified**.
- Statuses: `proven` · `assumed` · `deferred` · `not verified: <reason>`.
- **Missing proof never blocks a draft.** It is disclosed on the page, in the PR's Proof section
  and in the handoff's Needs-you. **Real defects do block.**

**What deep contracts owe:**

| Contract | Owes |
|---|---|
| tx construct/sign/submit | a real end-to-end transaction |
| auth / KYC gate | a real signed-in run through the gate |
| persistence | state survives relaunch + the upgrade path |
| displayed money | the value against a second source, both populated and zero |
| security posture | the negative case |

**Real-transaction rules:** reversible legs on a stable pair (small amount out, then MAX back),
a funding floor (below it, a top-up goes to Needs-you), and the evidence is the durable
post-state, not a toast.

### 7.2 Verify index (`verify/review/INDEX.md`)

```
# <T> — final state · by item
Build: <fingerprint> · commit <sha> · sim: <name>
Summary: … / How to try it: … / CHANGED: … / PROVEN BY: …
| # | Asked | Now | Proof | Status | Build |
Not verified: … / Forced state: … / History: …
```

`verify-index.py` renders `index.html` and **exits 3** on anything else: an extra heading, an
orphan PNG, a missing item, a row not on the latest build.

| Mode | Does |
|---|---|
| `--plan-check` | validates the plan before work |
| `--affected` | after a fix, lists rows to re-prove; untouched sim/mock/api rows carry their capture forward with a git-checked note; tx rows never carry |
| `--require-demo` | SHIP's gate |

- Old captures move to `verify/archive/<n>/`. Hero images are `A<n>-<slug>.png` (+ `-before.png`).
- The **demo reviewer** runs once per final pass. Its fixes are made in place and journaled as
  `demo fixes:`.

### 7.3 Slot pool (warm worktrees)

Fixed `.worktrees/slot-NN` roots, up to 20.

**Why fixed paths:** DerivedData is keyed by project path, so a fixed path stays warm (and Xcode
GUI shares it). The harness **never passes `-derivedDataPath`**.

- **Ledger:** `slots.ledger` TSV `slot state ticket branch claimed_at released_at`. Every reader
  and writer takes one kernel lock (`slot-lock.py`). A slot is reserved (`claiming`) before any
  mutation.
- **`claim <T> <branch>`:**
  1. `git fetch origin main` (a fetch failure is surfaced, never used stale).
  2. **Allocation gate:** refuse a new claim while ≥5 finished runs (PR merged or closed) still
     hold slots, and print the cleanup commands.
  3. Pick the freshest free slot, else grow the pool, else refuse.
  4. Refuse if the slot has uncommitted work.
  5. **Switch in place:** `git reset --hard` + `git clean -xdffq -e .harness-sim`, then switch or
     create the branch from `origin/main`. **Never** worktree remove + add (that rewrites every
     mtime and forces a cold build).
  6. Erase the slot's simulator only when the ticket changed (uninstall apps, reset keychain and
     privacy, drop the sign-in marker).
  7. Seed the git-ignored build inputs (developer config with keys, test-account env) by **copy**, not
     symlink.
- **Other subcommands:** `assert <T>` (owner, branch, ROOT) before any work · `release` (only via
  cleanup; also stops the slot's build daemon) · `list` · `debt` · `--takeover` (a new controller
  claims after confirming the old one stopped).

### 7.4 Simulators

`ensure-sim.sh` is the entry point; `sim.py` (Python standard library only) coordinates.

- **One sim per slot.** Its UDID is recorded in `<ROOT>/.harness-sim`. Name:
  `<model>-<app>-slot-NN`.
- **Pins:** `toolchain.local.json` `{"device": "<SimDeviceType id>", "runtime": "<SimRuntime id>"}`
  (env overrides allowed). **Never auto-pick the latest.**
- **Ensure is the only boot path:** boot → wait for healthy SpringBoard and display → re-boot once
  → on a second failure, stop, log to `sims.events`, 5-minute cooldown.
- **Per-device kernel lock** on every device operation.
- **UI leases** (`--acquire --owner`, `--release`, `--check-ready`) hold a device across tool
  calls; a lease goes stale when its owner dies. `--exec -- <cmd>` runs a command under the lock.
- **Prep:** `--prep` applies `device-prep.yaml` **while the sim is shut down** (app-group plist
  one-time flags, feature flags, light appearance, reduce motion). Writing while booted is
  clobbered by cfprefsd.
- **Never:** `simctl shutdown all`, quitting Simulator.app, restarting CoreSimulatorService, or
  touching the owner's manual-test sim (listed in `environment.md`).
- **Sign in once per run:** a `sim-state/<udid>.signed-in` marker.

### 7.5 Build backends

`build.sh <ROOT> <udid> build|test|build-for-testing|install|fingerprint ['-only-testing:…'] [log]`

- **Backend:** `build-backend.local` (plain `xcodebuild`, or a faster second backend if you have one).
  **Tests always use xcodebuild.** A second-backend failure never silently falls back.
- **Content-addressed reuse:** the fingerprint covers tracked and relevant untracked sources,
  ignored build inputs, package pins, action and destination. **HEAD is not hashed,** so a commit
  after a build keeps its proof. A recorded PASS is reused.
- **Install marker** (UDID, bundle id, fingerprint, executable hash): install only on a mismatch.
- **Destination is always a concrete `id=<udid>`.** A generic destination resolves to x86_64 and
  fails at link against arm64-only native libraries, which looks like a code bug.
- **0 tests executed = failure.**
- **Test-target edits need `build-for-testing`,** because the scheme's build action excludes the
  test target.
- Agents read only a first-failure excerpt of ≤60 lines. Receipts record wall time and a reason.

### 7.6 Driving the app: MobileBuildMCP (formerly XcodeBuildMCP), pinned version

- **Install and registration:** installed with npm into a pinned folder, registered as a
  **local-scope** MCP server `mobilebuildmcp-ui` with only the `simulator,ui-automation`
  workflows. Codex uses the same binary's CLI.
- **Rules:**
  - `simulatorId` on **every** call. Session defaults are disabled, so subagents sharing a server
    cannot clobber each other.
  - HID stabilization 200 ms (a tap fix on the newest Xcode).
  - Act on refs from the latest snapshot (they expire after 60s). Every action returns a fresh
    snapshot, so don't call `snapshot_ui` right after one.
  - Assert with `wait_for_ui`, never `sleep`.
  - A tap that changes nothing → retry once as `touch`. Read `type_text` values back.
  - **One call at a time per device.** Parallel simctl calls can wedge CoreSimulator, and the only
    recovery kills everyone's sims.
  - Off limits: boot, open, build and session tools (the scripts own those), and desktop clicks.
  - Read the area's nav doc first. Prefer deep links.
  - Launch with an env var that masks the seed-entry field.
  - Scripted UI-test suites are not used for proof in runs; the probe agent drives the app.

**Secrets never pass through the model.** The seed and OTP are typed by a script:
`tap-guard.py drive … type-text --text-env <SEED_VAR> --env-file <ROOT>/ios/test-wallet.local.env`.
It first checks that the field reads masked (`0 words entered`). The OTP comes from a script that
reads a test inbox API and types inside a command substitution with output discarded.

**Tap guard** (`tap-guard.py`). It was added after a ref-based tap on an innocent control fired a real transaction:
the control's centre sat under the confirm button while the keypad was up.
1. Before every simulator MCP action and every Bash call, it resolves the tap point.
2. It reads the **live accessibility tree**, modeling covering (later elements draw on top).
3. It refuses when the target is value-moving:
   - ids of controls that execute or sign;
   - a value verb on a value-flow screen (amount field, keypad, review sheet);
   - "Confirm" or "Approve" anywhere.

- `allow --udid U --item A<n>` arms the next tap(s) for a `proof: tx` item, or for a `proof: mock`
  item only while the app runs against a live mock that serves that control.
- **Raw shell taps** (simctl, AXe, idb, cliclick) are refused. `drive` is the only guarded shell
  path.
- Logged to `logs/tap-guard.jsonl`. A human-only off switch exists. Fixture tests use scrubbed
  real UI trees.

### 7.7 Reachability ladder (how to reach a state to prove it)

| Rung | Instrument |
|---|---|
| 1 | an existing `-Mock*` launch argument |
| 2 | a runtime feature-flag override |
| 3 | dev backends / demo data |
| 3½ | the mock backend |
| 4 | env vars / preferences |
| 5 | network shaping |
| 6 | `simctl` injection (deep links, push, defaults) |
| 7 | a real transaction |
| 8 | a DEBUG scaffold (one rebuild) |

- Scaffold lines are marked `// SCAFFOLD(<T>):` and **reverted by default**.
- A kept `-Mock` argument must pass a 4-part bar (permanently unreachable otherwise, a shipped
  surface, a named future consumer, can't fold into an existing argument) and needs the owner's
  keep by name at SHIP.
- Captures taken via flag, mock or scaffold are labelled **Forced state**.

### 7.8 Mock backend (`build-ios-harness/mock/`)

A Node 24+ `server.ts` (runs `.ts` directly, no build step), controlled only through `mock.sh`:

```
start <backend> [--port auto] [--scenario id] [--proxy] [--record] [--lan]
scenario <port> <id> · reset <port> · journal <port> [--invalid] [--unmocked]
stop <port|--all> · list · smoke · check <backend>
```

**Pack layout:**

```
backends/<name>/
  backend.json          # name, upstream
  routes.json           # ordered, first match wins: fixture | handler | proxy, + schema, query matcher
  scenarios/_base/  scenarios/<feature>.<area>.<state>/   # overrides only; "$extends" allowed
  schemas/*.request.json  *.response.json
  handlers/*.ts         # (req, ctx) => ({status, body}); ctx: scenario, store (Map), fixture(name), warn
  check.ts              # pack flow check
```

- **Fixture:** `{status, headers, body, $delayMs}`. The sequence form
  `{$sequence: […], $then: "last"|"loop"}` steps per request and is used for polling states.
- **Strict:**
  - an unmocked route returns **501**;
  - a schema miss returns **400** `mock_contract_violation` and is journaled;
  - **never return 401** (it triggers the app's auth refresh; use a 500);
  - the journal never stores headers;
  - `--record` saves to `local/`, and recordings are redacted before use;
  - an admin page lives at `/__mock`.
- **Proof:** the plan says `proof: mock — <scenario-id>`. After the drive,
  `journal --invalid --unmocked` must print nothing.
- **Mock-only tickets:** sign/submit items are proven by building and signing locally, **never
  broadcast**. A named integration ticket owes the real proof.
- **Pointing the app at the mock** needs an app-side URL override (e.g. a launch argument for one
  backend's base URL). Without one, add an app ticket first.

### 7.9 Design review against Figma

- **Investigator rules:**
  - one frame per design-context call;
  - four-sided padding, with gap kept separate from padding;
  - geometry from metadata, tokens from variables, and the screenshot only to ground what the
    frame is;
  - Code Connect wins verbatim;
  - every element gets a forced classification: `reuse | extend-DS | promote-to-DS | one-off (justified) | import-asset`;
  - icons need an icon **and weight** catalog match;
  - flag, don't guess.
- **Delta statuses:** `unchanged` (goes on a keep-out list the code reviewer checks), `modified`,
  `added`, `removed`.
- **Verify** captures the PNG + `<name>-a11y.json` (frames in points). The design reviewer
  compares row by row.
  - Wrong render → `UI_MISMATCH` → fix loop, ≤3 rounds. An open `fidelity-break` after that is
    named in the PR Notes.
  - Wrong spec suspected → `SPEC_SUSPECT` → a fresh investigator, cap 1.

### 7.10 PR media

- `pr-media.py pick` lists proven captures, refuses secret screens (seed, keys) and flags dev-menu
  screens. The agent writes `reports/pr-media.tsv` (2–6 `file<TAB>label` lines + a `look` line).
- `publish <run> <pr>` uploads through GitHub user-attachments (nothing is committed) and PATCHes
  the body: screenshot tables + the look line + the body text. Unchanged captures keep their URLs.
- `gate` **exits 3 if a UI diff ships with no screenshot.**

---

## 8. Review system

### 8.1 Code-reviewer modes

| Mode | Range | Extra inputs | Checks | Report |
|---|---|---|---|---|
| QUICK | `origin/<base>...HEAD` | `intent.md` | triggered sections | `quick-review.md` |
| BATCH | `batch_base...HEAD` | packet, plan, spec | named ids, else triggered | `batch-<id>-review.md` |
| FINAL | full branch | plan, Figma specs | every check | `internal-review-round<N>.md` |
| DELTA | fix shas | prior report, changed neighbourhoods | checks the delta can trigger | `internal-review-round<N>.md` |

**Method.** Read around every changed region and ask:
- Which sibling guard did this skip?
- Which clear, reset or cancel path mirrors the path it extended?
- What happens on failed, nil, empty or cancelled?
- Can a late async result land after state changed?

Plus:
- **Mechanism check:** a change far beyond the smallest root-cause fix is P2 unless the plan
  says why.
- **Also hunt:** crashes on data-driven values, async effect lifecycle, main-thread and storage cost,
  DS and icon conventions, Figma keep-out elements touched, unstaged catalog changes, comment
  bloat (P3).
- **Out of scope:** formatter-owned style, taste, and decisions the plan already made.

**Severity:**
- **P1:** broken mainline, a crash, data loss.
- **P2:** a real bug on an edge, race or failure path.
- **P3:** advisory.
- **Lesson floor:** a finding citing `check: RC-n` is at least P2 (`review-floor.py`). A replay
  showed 9 of 13 lesson-caught bugs had been filed as P3, which never blocks.

**Report:**
- Header: mode, range @ sha, counts, checks swept, noise rules honored, `Mechanism:` line.
- `## Verdict`: `CLEAN | FINDINGS: n (P1 a · P2 b · P3 c)`.
- `## Findings`: `### n. [P2] title — file:line · check: RC-id|fresh` with Trigger · Impact ·
  Evidence · Fix.
- `## Suppressed by noise rules`.
- The report is created **within the first three steps** as `IN PROGRESS`, so a cut-off still
  leaves a file.

**Triage (done by the implementer, never the reviewer):**
- valid P1/P2 → fix + `correction --origin internal-review`;
- invalid → journal the evidence-backed rebuttal;
- too large → back to PLAN;
- P3 → fix it if small and safe, else journal `P3 not fixed:` (it lands in the handoff).

**What a fix round owes:**
- docs-only or comments-only → no build;
- a compile-affecting rename → one build;
- behavior → re-prove the affected items.

**Review line** carried to SHIP, e.g. `review: 3 found → 2 fixed · 1 rebutted (round 2 CLEAN)`;
`review: not run` is stated, never omitted.

### 8.2 `review-checks.md` (the learned checklist)

It opens with a section index: `| Section | Read it when the diff… |`. Sections:
- async effects and cancellation;
- loading, caches and account identity;
- guards, values and wire contracts;
- views, presentation and components;
- scripts, docs and debug arguments;
- noise rules.

Each entry is `**RC-n · Title.**` + the rule + why it matters. Provenance sits in a separate file
under the same id. Two examples:

> **RC-1 · Stale-async identity.** An effect that awaits and then writes shared or selected state
> must prove the world it captured still holds at write time. Either the response carries its
> owner (account or id) and is compared with current state, or the effect is cancelled by every
> action that invalidates it (reset, explicit user choice, sign-out). When several
> await-then-delegate paths reach the same navigation, each path needs the guard.

> **RC-5 · Cancellation ≠ failure.** For any `cancelInFlight` effect whose triggers this diff
> multiplies, a superseded run must not be logged or tracked as a real failure. Short-circuit on
> `CancellationError` or `URLError.cancelled` before the failure path.

**Noise rule format:** `NR-n · <class>. <what not to flag + why> (provenance: rebutted on 2+ PRs)`.

**Amendments:** `AMENDMENTS.md` next to each skill and `*.amendments.md` next to each agent hold
active retro entries, read first, winning on conflict. Current policy prefers editing the
authoritative rule in place, so they are usually empty.

---

## 9. Ship and PR

**Branch and commits:**
- Branch: the tracker's suggested name, lowercase `<team>-<n>-<slug>`. Ad-hoc runs use
  `<user>/<slug>`.
- One commit per step, conventional subjects.
- **No co-author, no tool attribution, no session links.** Never stage harness files or
  `Package.resolved`.

**SHIP pre-push checks (in order):**
1. The journal exists.
2. `fix_round` is consistent (it counts only rounds opened by the owner).
3. No open valid P1/P2, no `fidelity-break` after round 3, no unresolved `RUNTIME_BROKEN`.
4. `verify-index.py --require-demo` exits 0 (else `NEXT: BATCH` for a verify-only batch).
5. A new `"-Mock…"` argument in the diff without approval on record → `NEEDS_DECISION`.

**Title:** `[<TICKET>] <user-visible change>`, ≤70 characters, no conventional-commit prefix. It
must survive any title-rewriting bot the repo runs.

**Body** (≤ ~1,500 characters of prose; CI caps it at 2,000):

```markdown
Try it: <entry route>

## What
<2–5 lines, release-notes voice>

## Proof
- <item in plain words> — proven on simulator | proven by unit test | checked in code | proven with a real transaction | not verified: why

## Notes
<[med] defaults, deferred gaps, kept mock args + reason, open P3s, disclosed defects — statements only>
```

No test plan, checkboxes or footer. Screenshots are prepended by `publish`.

**Preflight:** the team's own checkers, run from MAIN against ROOT: `check --pr origin/<base>`
and `pr-check --title … --body-file … --draft`. These are the same checks CI runs.
- Exit 0 passes; exit 4 means the wording needs human judgment; exit 1 stops delivery.
- A 25-word sentence cap.
- A grep refuses `generated with|co-authored-by|noreply@anthropic` in the body and commits.

**Push:**

```
git -C <ROOT> push -u origin <branch>
gh pr create --draft --base <base> --head <branch> --assignee @me --title … --body-file …
```

- No `--reviewer`.
- An existing PR is updated by the push. A behavior change also rewrites the title and body, via
  `publish`, never `gh pr edit --body-file`, which would drop the screenshots.
- A colleague's PR (`push_to`) gets fast-forward pushes only.
- **The only force-push:** an owner-requested rebase. Capture the remote OID, then
  `--force-with-lease=refs/heads/<b>:<oid>` once. If the OID moved, stop.

**Draft-only boundary:** never request reviewers, tag bots, watch CI, mark ready or merge.

**Handoff** (`reports/handoff.md`, checked by `handoff-check.py`):
- **Top ≤5 lines:** PR link, lane, summary, `k/n items proven`, the review line, the verify page
  path.
- **`## Needs you`:** only `- [device|product|approval|risk] <what> — why: <one line>`, or exactly
  `Nothing needs you. Good to ship.`
- **`## Decided for you`:** statements only. Every not-verified, assumed or deferred item, P3s not
  fixed, rebutted findings, `[med]` defaults, demo fixes, slow steps.

---

## 10. Metrics, scorecard, retro

### 10.1 Scorecard

`scorecard.py <run> [--github] [--ledger] [--refresh] [--check-fires --last N]` →
`task/<T>/scorecard.json`, upserted into `metrics/runs.jsonl`. **Missing data is null, never 0.**

| Group | Fields |
|---|---|
| identity | `run, branch, base, harness{protocol, definition, host, adapter, completed_definition, changed_during_run}, lane, deep_contract` |
| steps | `planned, done, blocked, fix_steps` |
| reviews | `plan_review, batch_review, internal_review{rounds, p1, p2, p3, final}, checks_fired[]` |
| PR | `number, state, is_draft, merged, human_reviews, human_change_requests` |
| journal | `entries, gates, assumptions, corrections{owner_code, owner_process, internal}` |
| builds | `attempts, failed, reused, build_wall_seconds, median, max, test_seconds, install_seconds` |
| verify | `states_attempted, states_reached, unverifiable, instruments, scaffolds, tx_performed, review_captures, ui_probe_seconds` |
| tokens | `input, output, cache_write_5m/1h, cache_read, est_cost_usd, agents{<agent>{tokens, spawns, turns, max_ctx, over_150k, poll_turns, images, task_output_reads}}` |
| efficiency | `agents_spawned, bootstrap_floor_share, max_agent_ctx, polling_turns, router{turns, max_ctx, share}, timing{kickoff_to_pr_h, active_h, owner_idle_h, phase seconds}` |
| outcome | `grade, grade_reasons, acceptance, needs_you, needs_you_tags, decided_for_you, retro{class, batch_size}` |

**Token accounting:**
- Sessions are found by the `Detected: <T> ·` text plus `logs/sessions.txt`.
- Usage is deduped by message id and attributed per subagent transcript.
- Priced from `pricing.json` as list-price equivalents. On a subscription this measures quota,
  not money.

**Grade** (mechanical, first match wins; the retro explains the letter but never changes it):

| Grade | Condition |
|---|---|
| null | no PR |
| D | ≥2 owner code corrections, or a fix round the owner opened |
| C | `fix_round ≥ 1`, a human change request, or a plan defect after approval |
| B | exactly 1 owner code correction, or post-ship CI red |
| A | clean |

**Diagnostic budgets:** `max_agent_ctx` ≤250k · polling turns 0 · task-output reads 0 · images
≤50 per probe · plan review ≤2 rounds and ≤5 blockers · router share of cost ≤8% · router turns
≤12 + 8 per unit.

**Version hash:** `harness-version.py --host claude|codex` hashes **executable behavior only**
(~88 core files + adapter files). It leaves out metrics, changelogs, notes and ledgers. Runs are
compared only within one definition hash; across versions a comparison is "directional".

**Weight budget:** `harness-weight.py` measures total runtime prose (~386 KB in ~59 files) and
the bytes each unit must read before its first action (router ~24k, PLAN ~45k, BATCH ~46k,
QUICK ~33k, code-reviewer ~16k). A retro may not grow either number.

### 10.2 Retro (`/build-ios-retro`, autonomous, every 5 version-stamped runs)

1. Open batch `RB-<date>-<n>`. Measure weight before. Collect the 5 cards and compare within one
   hash.
2. **Start from escapes:** owner code corrections, fix rounds, PR change requests, post-ship
   defects. Name the layer that should have caught each (plan, work, verify, review, ship,
   process). Then repeated friction, redundant builds/agents/reads, stale instructions, expired
   WATCH items.
3. **Fix ladder:** (1) code: script, hook, lint, parser, selftest → (2) a review check → (3)
   prose, only after 2 runs with a named signal. **A prose rule that fails is replaced by 1 or
   2, never reworded.**
4. **Decide each candidate:**
   - **APPLY** needs causal evidence (a deterministic contradiction or 2+ independent runs) and
     must generalize, be reversible, name its metric, fit the budget, and touch no authority
     boundary.
   - **WATCH** expires after 2 batches.
   - **DISCARD** needs a reason.
5. **Authority boundary** (never auto): permissions, push/merge, wallet/tx safety, product policy,
   user-decision boundaries. These become WATCH, `requires_owner: true`.
6. **Checklist discipline:** a new RC needs 2 independent escapes with the same trigger. Checks
   with 0 fires in 90 runs retire (≤3 per week).
7. **Weekly release cap:** once changes are applied this ISO week, further APPLYs wait, except
   fixes for broken scripts or safety.
8. **Move, never delete:** removed text goes verbatim to `notes/`.
9. **Close:** re-measure weight ("no net growth"), write `reports/retro-batch-<id>.md`, append
   `retro-batches.jsonl`. Each change gets a `changes.jsonl` row (`id, date, rung, files, change,
   evidence_runs, target metric, baseline, watch window`) and a CHANGELOG line.

---

## 11. The goal-first variant: `north-ios`

**Why it exists:** the staged harness is safe but heavy on process. With stronger models, a
single agent with a clear goal, hard limits, a toolbox and a **machine-checked definition of
done** can choose its own route. It reuses every build-ios script and agent unchanged.

- **Invocation:** `/north-ios <T> [--mc <slug>] [--base <ref>] [--auto-push] [--unattended] | cleanup <T>`.
- **Run id:** `north-<T>`, so a staged run and a north run of one ticket never share a folder.
- **Run folder:** `task/north-<T>/`.

### 11.1 SKILL.md outline (~1,700 words)

1. **Goal.** Deliver `<T>` as a draft PR that does what the ticket (and the hub contract) asks,
   matches Figma, and is proven on the run's own simulator. A reader of only the PR knows what
   changed, how each item was proven, and what is unproven.

2. **Done means: `north-done.py <T>` exits 0.** Prose cannot substitute for it.
   1. **Build and tests on the final tree:** a build PASS for the exact clean tree with HEAD equal
      to the PR head, then a later test PASS (or build-for-testing when no item is `unit`).
   2. **Acceptance:** `plan.md` has 2–6 items, each with one proof method, and an `## Evidence`
      table with one row per item: `proven` or `not verified: <reason>`. Sim and mock rows name a
      capture that exists.
   3. **Risk areas:** `Risk areas: transactions | auth | persistence | money | security | none`.
      Each area needs a tagged item with a non-static proof; `transactions` needs `tx`. A risky
      item cannot be `not verified` without an owner waiver.
   4. **Figma:** a `Figma:` line (links, or `none — <why>`). With frames, the latest design review
      says `Verdict: MATCH`.
   5. **Independent review:** the latest review report covers HEAD (`Range: … @ <sha>`) with no
      open P1/P2.
   6. **The PR:** open, draft, head = HEAD, `## Proof` with one line per item, and state
      `phase: DONE`, `pr:` set, no `waiting:`.

   `--offline` skips the GitHub and fingerprint calls. Waivers come only from the owner, are
   quoted in `## Waivers`, and are reported as WAIVED, not PASS.

3. **Hard limits (MUST):**
   - claim only through `slot.sh claim north-<T>`; edit only in that root;
   - test wallets and the run's own sim only; value taps only for `proof: tx` via the tap-guard
     `allow`;
   - draft PRs only: no ready, reviewers, merge or CI watch; only the lease-push exception;
   - push only with `--auto-push`, `--unattended` or a yes;
   - no secrets in any artifact; explicit staging; no harness files; no attribution;
   - the hub folder is read-only except `clarify/<T>.md`;
   - never weaken tests or invent values;
   - product calls go to the owner; everything else is the run's to decide.

4. **Tools menu:**

| Need | Tool |
|---|---|
| worktree | `slot.sh` |
| simulator | `ensure-sim.sh` |
| build / test / install | `build.sh` |
| drive the app | agent `ui-probe` |
| Figma delta-spec | agent `figma-investigator` |
| render vs spec | agent `design-reviewer` |
| code review | agents `code-reviewer` (QUICK/FINAL/DELTA) + `fresh-eyes-reviewer` |
| spec questions | agent `mc-lookup` |
| value tap | tap-guard `allow` |
| mock backend / OTP | `mock.sh`, `otp.sh` |
| journal / waiting mark | `journal.py`, `waiting.py` |
| PR checks + media | team `check`, `pr-check`, `pr-media.py` |
| done | `north-done.py`, then `north-scorecard.py` |

   Device and build commands are prefixed `RUN_ID=north-<T>`. The agent guard still forces
   foreground helpers.

5. **Repo knowledge, read on trigger:** the figma-rules skill, design-system, review-checks,
   build, sim-and-ui, verify-recipes, mocks, conventions §Code, the repo's nav and flow docs, and
   **five Apple Xcode agent skills** exported from Xcode (SwiftUI specialist, xctrace, and
   accessibility dynamic-type, VoiceOver, contrast).
   - Repo, DS and Figma conventions win over Apple's guidance.
   - Check API availability against the minimum OS.
   - Apple docs return Markdown when `.md` is appended to the URL.

6. **Lessons that cost the most** (~12 one-liners):
   - a signing change shipped on compile-only proof;
   - a misplaced tap fired a real transaction;
   - "not a regression" claimed without running main;
   - credit taken for an app-wide poll's effect;
   - a fix repaired one instance and missed the class;
   - a font-weight runtime trap;
   - a flag default assumed reachable;
   - Figma rows never checked on screen;
   - a green app with a broken test target;
   - re-asking answered questions and sleep-polling;
   - a stale nav doc;
   - driving an old build or a wallet-less sim.

7. **What you decide:** route, plan depth, agent split, review rounds and step order, sized to
   the ticket. Stop only for a product question, a blocker or delivery. **Fix your own
   environment first.**

8. **What to record:**
   - The first reply of every session: `North: <T> · <status>`. Append the session id to
     `logs/sessions.txt`.
   - `inputs.md` verbatim.
   - A flat `state.yaml`.
   - `plan.md` in the checker's shape.
   - The journal: one `correction --origin owner` per reported problem, one `decision` per
     questionable call, one `verify-step` per proof attempt.
   - Reports with build-ios names.
   - At delivery: the scorecard with `--github --ledger`, then a reply of under 10 lines.

### 11.2 Run-file contracts (`references/run-files.md`)

**`state.yaml` keys:** `run, ticket, harness: north-ios, harness_definition, harness_shared_definition, harness_started_at, harness_completed_definition, branch, base, slot, worktree, phase, pr, lane, risk_areas, fix_round, mc_slugs, clarify, auto_push, unattended, waiting, waiting_reason, started, done`.

**`plan.md` shape the checker reads:**

```
Risk areas: money
Figma: <links> | none — <why>

## Acceptance
A1. <statement> — proof: sim · risk: money
A2. <statement> — proof: unit

## Evidence
| # | Status | Capture / test |
| A1 | proven | verify/review/A1-balance.png |

## Waivers
<quoted owner waivers, or none>
```

### 11.3 Its own metrics

- `north-scorecard.py` is a trimmed **copy** of the build-ios scorecard (not an import) with the
  same grade rule, writing to its own ledger.
- `north-version.py` hashes only north's own files, including the Apple skills.
- The tap guard resolves `north-<T>` slots to its plan to find `proof: tx` items.

**Size:** ~30 files plus 3 scripts. Most of the bytes are the Apple skills.

---

## 12. Setting it up on a new Mac

1. **Toolchain:**
   - Xcode (the version the project format needs), selected; the pinned simulator runtime and
     device type installed;
   - your linter and `gh` (`brew install swiftlint gh`, or your equivalents);
   - Node 24+ (mock server);
   - Python 3 (all harness scripts are standard library only);
2. **Team repo setup:** install the pre-commit hook; get the developer config from the team
   (secret) and run the team's worktree init script.
3. **Harness files:** restore the git-excluded harness from the hub's backup, then add the
   `.git/info/exclude` block (§2.1).
4. **Machine-local config:**
   - `toolchain.local.json` `{"device": "<SimDeviceType id>", "runtime": "<SimRuntime id>"}`;
   - `build-backend.local` (your build backend choice);
   - `config/environment.md` naming the owner's manual-test simulator the harness must never
     touch;
   - `ios/test-wallet.local.env` (test seed variables, a second test wallet, the test-inbox
     credentials). **Never commit; never let the model read it.**
5. **MobileBuildMCP:**
   1. `npm install --prefix <pinned dir> mobilebuildmcp@<version>`.
   2. Create an **empty** directory as its cwd, so no repo config overrides it.
   3. Register it at local scope:
      ```
      claude mcp add -s local mobilebuildmcp-ui -- <pinned dir>/node_modules/.bin/mobilebuildmcp
        # env: ENABLED_WORKFLOWS=simulator,ui-automation · DISABLE_SESSION_DEFAULTS=true ·
        #      SENTRY_DISABLED=true · HEADLESS_LAUNCH=true · AXE_HID_STABILIZATION_MS=200 · CWD=<empty dir>
      ```
   4. Start a new session and check `claude mcp get mobilebuildmcp-ui` → Connected.
6. **Other MCPs and CLIs:**
   - Figma **remote** MCP (sign in through `/mcp`; don't use the desktop-app server);
   - the tracker MCP (read by default);
   - chat connector (pull only);
   - `gh auth login`;
   - optional: tailscale (OTA install page, mock `--lan`).
7. **Hooks:** write `settings.local.json` (§3.2), `additionalDirectories` for the hub's tasks, the
   user-level no-inline-shell hook, and the zsh options.
8. **Mock packs:** the first `mock.sh start` runs `npm ci` itself. Packs that need per-account
   data learn it once with `--record` into `local/`.
9. **No manual slot or sim setup.** The first `/build-ios <T>` creates `slot-01` and its sim
   lazily (the first build is cold), preps the device, and types the seed through the guarded
   script.
10. **Validate:** `harness-selftest.sh` plus every `*-selftest.py` / fixture test. None of them
    touch a real simulator.

---

## 13. Lessons worth stealing

- **Keep the orchestrator thin and enforce it with a hook.** The router was measured at 7–15% of
  spend, partly from reading diffs and logs. Heavy work goes in subagents whose context dies on
  return; only an envelope comes back.
- **Foreground helpers only.** Background launches led to polling and reading whole transcripts.
- **Hand off at ~200k context.** Each turn re-sends the context, so a fresh agent re-reading disk
  state is cheaper. Disk state must be complete enough to resume.
- **Fixed worktree paths keep builds warm.** Never remove + re-add, never `-derivedDataPath`.
  Switch in place; erase the sim only when the ticket changes.
- **Concrete simulator destinations.** Generic ones pick x86_64 and fail at link on arm64-only
  native libraries.
- **Plain builds don't compile the test target** under a test plan: use `build-for-testing`.
  **0 tests run is a failure.**
- **Simulator flakiness on new Xcode:** HID stabilization, a retry as `touch`, read typed text
  back, one call per device at a time.
- **Prefer accessibility text over screenshots.** Keep images inside short-lived probe agents
  with a budget.
- **Value-moving taps need a code guard, not prose.**
- **Secrets are typed by scripts, never via MCP arguments** (MCP args and results are visible to
  the model). Mask the field and verify the mask first.
- **App-group plist writes need the sim shut down** (cfprefsd caches them).
- **A device or runtime named in a spec is a preference, not a gate.** Runs that refused to prove
  on another model stalled six tickets.
- **Bypass mode still prompts** on inline `sh -c`, `rm $VAR/*` and relative `rm dir/*`. Zsh
  NOMATCH/EQUALS caused dozens of aborts per run.
- **A container's accessibility id erases its children's.** Put markers on leaves and read ids
  from a live dump.
- **A SwiftUI "type-check timeout" after adding a modifier** is chain-global: extract a
  `ViewModifier`.
- **SourceKit diagnostics inside worktrees are phantom.** Trust the build.
- **Missing proof is disclosed, never blocking; defects block.** Never relabel a proof method.
- **Re-prove only what a fix touched,** through an item → step → files map.
- **The demo reviewer stops "evidence trail" pages.** The owner wants the end state per ask.
- **Use two reviewers:** one with the checklist and one cold, with no plan or checklist. Past
  misses become a severity floor.
- **Missing scorecard data is unknown, not zero.** Compare runs only within a version hash.
- **Never interrupt for what a standing flag answers.** A script validates the handoff, so
  Needs-you holds only real asks.

---

## 14. Adapting it to your app

- Your app's **stack is irrelevant** to the harness. It only cares about:
  - a build script with fingerprints;
  - a test command;
  - a lint hook;
  - a way to reach states (mock args, flags, a mock server);
  - nav docs for the UI driver.
- Start with the **quick lane + one cold reviewer + verify index + handoff**. Add the slot pool
  once you run 2+ tickets at a time, and the tap guard if any button moves money or data.
- Write **your own design-system traps** and **nav docs** early. They pay off in every UI run.
- Seed `review-checks.md` from your real past bugs. Keep each check two sentences, triggered by a
  diff shape.
- Try **north-ios first** if your models are strong and you want less process. Keep the done
  checker, the hard limits and the tap guard non-negotiable.

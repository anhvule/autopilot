# Deep dive: the backend API build harness

> Companion to `agent-harness-blueprint.md` (§6.3). That doc gives the overview. This one has
> the full structure, stack, setup and flow, so your agent can rebuild it for its own backend.
> Names are generic: the harness is `build-api`, the repo is `api-repo`, and the planning hub is
> "mc". Hosts, account ids, org names, env values and people have been removed.

---

## 1. What the harness needs from your backend repo

The harness is stack-agnostic. Your framework, runtime, storage and module layout don't matter to
it. It needs these hooks into the repo, and nothing else:

| Need | Why | Example shape |
|---|---|---|
| A typecheck + unit test command that takes file filters | per-step checks, one full run at the end | `check.sh --root --log [files]` wraps it |
| A local dev server that takes a port | live calls and e2e; parallel runs need their own ports | any dev server with `--port` |
| A local database that each worktree can own | runs must never share or touch remote data | a per-cwd SQLite, or one DB per worktree in a shared container |
| Local migrations, forward-only | the plan reviewer checks numbering and pairing | `migrations/NNNN_*.sql` applied locally by the dev-server script |
| A machine-readable API contract | breaking-change detection before the PR | an OpenAPI spec the server can dump, diffed with `oasdiff` |
| A secrets file the model never reads | scripts copy or source it; the deny-list blocks the model | `.env` / dev-vars on the Claude deny-list |
| Repo guide files | every agent reads them first | `CLAUDE.md` / `AGENTS.md`: commands, error and logging conventions, compatibility rules for clients |
| Team CI checks you can run locally | the harness runs the same checks before push | lint, contract check |

The harness never deploys and never touches remote data. Deploys and remote migrations stay with
CI and humans.

---

## 2. Harness file tree

Everything below is **git-excluded** through `.git/info/exclude`, so it exists only on the
owner's machine. The hub backs it up (blueprint §8.3).

```
api-repo/
  .claude/
    settings.json                 # TRACKED (team): deny-list for secret files (see §3)
    settings.local.json           # local: statusLine, SessionEnd hook, additionalDirectories, plugin toggles
    skills/build-api/             # ROUTER  SKILL.md + AMENDMENTS.md (+ -archive)
      references/                 # run-root · mc-link · review-routing · fix-mode · failure-routing · handoff
    skills/build-api-quick/       # quick lane
    skills/build-api-plan/        # planner (+ references/plan-md.md, state-yaml.md)
    skills/build-api-work/        # worker (fix mode, rebase mode)
    skills/build-api-verify/      # final proof
    skills/build-api-ship/        # push + draft PR
    skills/build-api-retro/       # on-request retrospective
    skills/build-api-status/      # read-only table of runs
    skills/build-api-cleanup/     # teardown + archive
    skills/build-api-probe/       # environment self-test
    skills/build-api-upstream-probe/   # SKILL.md + probe.sh (holds the secret, prints none)
    agents/build-api-{planner,worker,quick,verify,ship,plan-reviewer,code-reviewer,mc-lookup}.md
    scripts/build-api-*.{sh,py,mjs}    # §2.1
    build-api-harness/
      README.md  HARNESS-STATE.md  CHANGELOG.md  PROPOSAL.md
      config.md                  # worktrees, secrets, tracker, flags, artifacts, SHA lineage
      conventions.md             # numbered rules → where each is enforced
      config/invariants.md       # I1–I14, loaded by EVERY context (§7)
      config/lanes.md  loading-index.md  execution-model.md  review.md
      config/code-and-checks.md  dev-and-data.md  metrics-and-amendments.md
      review-checks.md           # learned reviewer checklist RC-1..n
      proposed-amendments.md     # retro evidence ledger
      metrics/{runs,changes,retro-deferred}.jsonl
      notes/                     # text moved out of runtime files, verbatim
      retired/  statusline/ (gh cache)  ports.ledger  pricing.json
  .agents/skills/build-api*/     # Codex adapters (thin; they read the Claude skill by path)
  .codex/                        # Codex config, hooks (secret guard), agents/*.toml
  e2e/                           # vitest e2e suite (§8.3)
  task/<T>/                      # per-run state, ALWAYS in the main checkout
  .worktrees/<T>/                # per-run worktree
```

The team's own tracked skills (git workflow, test writing, test audit, schema critique, spec
writing, code comments, upstream endpoints) live in `.agents/skills/` with symlinks into
`.claude/skills/`. The harness reads them; it never edits them.

### 2.1 Scripts (one line each)

| Script | Does |
|---|---|
| `init-worktree.sh <root>` | seed a worktree: copy the secrets file with `cp -p` (never read), `pnpm install --frozen-lockfile`, snapshot `e2e/` |
| `clean-root.sh <root>` | undo the seed so `git worktree remove` works without `--force`; refuses paths outside `.worktrees/` |
| `ensure-dev.sh` | `--worktree` (lazy per-run dev server), `--shutdown` (SessionEnd), `--stop <root>`, `--gc`; hard-refuses `--remote` |
| `contract-diff.sh` | oasdiff of the run's `/openapi.json` vs prod, or vs a spec generated from the base branch |
| `check.sh --root --log [files]` | `tsc --noEmit` + vitest (targeted or full); writes result lines for the scorecard |
| `state.py` | `wait`, `resume`, `clarify`, `set`, `lane` (the lane test as code), `spec-gate`, `brief` |
| `journal.py <run> <stage>` | the only journal writer (`<type>: <text>` lines on stdin) |
| `handoff-check.py` | validates `reports/handoff.md` (with fixtures) |
| `review-floor.py` | raises any finding citing `RC-n` to at least P2 |
| `harness-version.py` | protocol + definition hash, stamped into state |
| `harness-weight.py` | runtime instruction bytes per unit (no-net-growth budget) |
| `notes-move.py` | moves superseded text verbatim into `notes/` |
| `scorecard.py` | per-run metrics card + trend ledger |
| `token-usage.mjs` | token and cost attribution across transcripts |
| `statusline.sh` | renders the session's active run |
| `*-selftest.*` | one selftest per script |

---

## 3. Settings, hooks, statusline

**Tracked `.claude/settings.json`** (the team's) contains only `permissions.deny`:
- `Read` and `Edit` on `.env*` and the secrets file (plus `**/` variants);
- about 50 `Bash(<verb> *secretfile*)` patterns for cat, less, head, tail, grep, rg, sed, awk,
  cp, mv, echo, tee, xxd, strings, source and similar.

The harness works **with** this list: only its scripts touch the file (copy, compare, delete,
or source one variable internally).

**Local `.claude/settings.local.json`:**

```jsonc
{
  "statusLine": { "type": "command", "command": "bash \"$CLAUDE_PROJECT_DIR/.claude/scripts/build-api-statusline.sh\"" },
  "hooks": {
    "SessionEnd": [{ "hooks": [{ "type": "command",
      "command": "bash \"$CLAUDE_PROJECT_DIR/.claude/scripts/build-api-ensure-dev.sh\" --shutdown" }] }]
  },
  "permissions": { "additionalDirectories": ["<hub>/tasks"] },   // read the hub's specs
  "enabledPlugins": { "<unused plugin>": false }                  // each plugin's skill list costs ~7k tokens per context
}
```

**User-level backstop hook** (PreToolUse on Bash): `no-inline-shell.py` blocks `bash -c '…'`,
`sh -c` and `rm` on an unguarded variable. Claude Code asks for approval on those even in bypass
mode, and that stalls unattended runs.

**Statusline example:** `⚙ T-451 WORK·3 4/5 │ <branch> ●2 │ +97 −64 │ PR#131 draft CI ◐ 2/3 💬1`.
- It finds the run from the router's `Detected: <T> · …` line in the transcript, so that line's
  format is load-bearing. Fallback: the newest `task/*/state.yaml`.
- gh data is cached for ~90 seconds and refreshed by a detached job, so rendering never waits on
  the network. It fails soft everywhere.

---

## 4. Entry, flags, lanes

`/build-api <ticket-or-context> [flags]` (the router skill pins `effort: medium`).

| Flag | Effect |
|---|---|
| `--quick` / `--full` | force a lane (`--quick` on a deep contract is refused) |
| `--mc <slug>[,<slug>]` | bind to hub spec folders |
| `--adhoc <slug>` | ticketless run (`adhoc-<slug>`) |
| `--base <ref>` | worktree base and PR target (hotfixes) |
| `--no-worktree` | read-only investigation in place; no dev server |
| `--auto-plan` / `--auto-push` | auto-approve the plan / ship without a gate, this run only |
| `--one-step` | the worker stops after one step |
| `--unattended` | autopilot mode: spec questions are parked, never asked |

The ticket regex accepts ids inside tracker URLs. Tickets for other platforms are redirected to
their harness. No ticket and no `--adhoc` → stop.

Other commands: `/build-api-status [T]` · `/build-api-cleanup [T] [discard]` ·
`/build-api-retro [T]` · `/build-api-probe` · `/build-api-upstream-probe <url> [--bearer-var|--api-key-var] [--save]`.

### 4.1 Lane selection: the consequence test

*"What would a client, a user's funds or stored data suffer if this change were wrong?"* It is
answered from `inputs.md` alone, before reading code.

- **full:** any **deep contract**: a public response schema or a field's meaning changes, a DB
  migration, auth or keys, value transfer or transaction building, caching of user-specific data.
- **quick:** no deep contract **and** one endpoint or module **and** the change fits in three
  plain sentences **and** no open product question **and** plan auto-approval is on (quick has
  no plan gate).
- **standard:** everything else.

The pick is **computed by a script**, so the reason and the lane cannot disagree:

```
state.py lane <RUN_DIR> --for intake|fix|escalation|rebase \
  --deep none|schema,migration,auth,value,cache --scope one|many --open no|yes \
  [--auto-plan] [--force quick|full] --reason '…'
```

- A resumed run keeps its lane.
- **A FIX round picks its own lane from the fix,** so most fixes are quick even on a full-lane run.
- A quick context that finds the lane was wrong returns `ESCALATE`.

| Lane | Plan review | Code review |
|---|---|---|
| quick | none (no plan) | one cold QUICK review against `intent.md` |
| standard | only if the plan proposes a meaningful change | one cold FULL review if the diff is meaningful |
| full | always | one cold FULL review, always |

**"Meaningful" means any of:**
- executable code changed (`src/`, migrations, worker config, e2e, scripts);
- a schema, endpoint registration or other consumer-visible contract changed;
- data handling changed (migration, cache or DB read/write, cache key or TTL, a derived amount or
  identity key);
- an auth, validation, error or upstream path changed;
- a test changed what it guards.

Comments, docs and harness files are not meaningful.

---

## 5. Flow, stage by stage

### 5.1 Core invariant ("single root")

The session always lives in the **main checkout**. One ticket gets:
- one worktree `.worktrees/<T>/` on its branch;
- one dev server on a **ledger-assigned port**;
- one local DB owned by that worktree (if your local DB lives under the cwd, isolation is free);
- one run folder `task/<T>/`.

Re-attaching is just `/build-api <T>` again.

### 5.2 Router steps

1. **Parse** the invocation.
2. **Resolve the root.** It must be main (`git-dir == git-common-dir`). Order, first match wins:
   1. the registered worktree;
   2. an existing `.worktrees/<T>`;
   3. the branch exists → add a worktree for it;
   4. otherwise `git fetch origin <base>` + `git worktree add .worktrees/<T> -b <branch> origin/<base>`.

   Every invocation re-seeds (idempotent) and refreshes `logs/main-tree.snapshot`, the tripwire
   baseline.
3. **Capture.** Create `task/<T>/{verify,logs,reports}`. `inputs.md` gets a timestamped section:
   the owner's message verbatim, the ticket and its comments (tracker MCP), and any chat thread
   the owner shared. **A failed MCP read stops the run.** Then compute the lane.
4. **Spec link** (if `--mc`): §5.6.
5. **Reconcile.**
   - Unparseable state → rebuild it from plan or intent plus `git log`.
   - Dirty root during WORK → resume at the verify of `current_step`. **Never re-implement.**
   - A plan step whose `commit:` sha is missing from git flips back to `[ ]`.
   - `waiting: owner` → this message is the answer, so run `resume`.
6. **Route.** First announce `Detected: <T> · root … · lane … · <phase> · <n/m steps> · routing to <X>`
   and append the session id to `logs/sessions.txt`. Then:

| State | Route |
|---|---|
| quick lane, PLAN/WORK/FIX | quick unit |
| no plan / plan unapproved | planning unit / plan gate |
| approved plan with `[ ]` steps | work unit |
| all steps `[x]`, not reviewed | review + proof |
| `reviewed == verified == HEAD ≠ delivered` | ship |
| `[!]` step, `GATE:`, `PLAN_DEFECT`, `REQ_GAP` | `wait`, then ask the owner |
| new problem after delivery | FIX |
| DONE without a scorecard | handoff + close |

### 5.3 Units

**Planning unit.**
1. The planner writes `plan.md`.
2. Plan review runs always on full, and on standard only if the plan is meaningful (a skip is
   journaled with its reason).
3. BLOCKERs go back to the planner in Revise mode. Round 2 only if earned. Still blocked → wait
   for the owner.

**Plan gate.**
- On a bound run, `state.py spec-gate --before work` runs first. An OPEN blocking clarify
  question stops the run.
- With auto-approve: ask any Open questions first (a short primer and self-contained options),
  set `plan_approved`, post a ≤6-line digest that starts "Understood: you want X", then start
  work.
- Manual mode: Approve / Re-plan with feedback / Approve and always auto-approve.

**Work unit.**
1. The worker runs every `[ ]` step: one step = one commit.
2. Cold FULL review → findings go back to the worker in Fix mode → at most one DELTA review.
3. Record `reviewed_sha`.
4. `verify --final-proof`.
5. When `reviewed == verified == HEAD`, set `AWAITING_SHIP`.

**Quick unit.**
- One context writes `intent.md`, commits, checks and proves each item, then returns
  `NEED: review`.
- The router starts a cold QUICK reviewer and continues `quick` with the report. `quick` fixes
  P1/P2 once.
- Under `auto_push` it **ships itself** (it reads the ship skill in its own context) and returns
  `DONE` with `PR:`.
- `ESCALATE` → new lane, `phase: PLAN`, planner starts with `intent.md`. The commits stay.

**Ship.** A bound run runs `spec-gate --before ship` first. With `auto_push`, it ships unless a
valid P1/P2 is open. A known defect always gets a gate: Ship draft / Hold / Found a bug.

**Handoff** → `handoff-check.py` until it exits 0 → **close** with `scorecard.py --github --ledger`.
No automatic retro.

### 5.4 FIX mode (problem after delivery, a rebase, or a repair after a cap)

1. Read the run card (`state.py brief`), not the old conversation. Confirm an ambiguous repro
   with the owner first.
2. **Settle the spec before dispatching.** A contract change relayed by another session, a chat
   thread or a hub doc is only a proposal until it is in `DECISIONS.md` or the owner says yes.
3. **Rebase only:** the worker's Rebase mode compares old and new with `git range-diff`.
   `BEHAVIOR: unchanged` → `reviewed_sha` carries forward, and only the affected items are
   re-verified.
4. **Otherwise:** one journal call opens the round (`fix_round`, `phase=FIX`, new review cycle,
   clears the three shas, journals a `correction`), then re-pick the lane with `--for fix`.
   - A quick fix appends `## Fix round N` items to `intent.md`.
   - A standard or full fix appends `F<N>.x` plan steps.
5. Both return `SCOPE: this run | pre-existing | unrelated`. Anything not caused by this run →
   a scope gate (bundle it or open a ticket).
6. Ship updates the same PR.

### 5.5 Run artifacts and state

```
task/<T>/
  inputs.md                 # verbatim, timestamped sections
  intent.md                 # quick lane
  plan.md                   # Goal & Risks · Decisions [high]/[med]/[assumed] · Open questions ·
                            # Acceptance A1..An (proof: static|unit|api|e2e) · Sources consulted ·
                            # Endpoints · Migrations · Steps (### N. title [ ] Files/What/Behavior/Verify · commit: <sha>) ·
                            # Deferred · Evidence
  state.yaml  journal.md    # journal: ## <ts> · <STAGE> · <decision|gate|correction|verdict|route|assumption|escalated>
  verify/round<N>/          # calls.md, calls/A<n>.json, e2e/, contract/, static.txt
  verify/INDEX.md           # the by-item page
  logs/                     # check/commit logs, main-tree.snapshot, sessions.txt, pr-body.md, range-diff
  reports/                  # plan-review-roundN, internal-review-roundN, quick-review*, handoff.md
  scorecard.json
```

`state.yaml` keys:
- **Identity:** `ticket, branch, worktree, base, lane, lane_initial, phase`
  (PLAN · AWAITING_PLAN_APPROVAL · WORK · AWAITING_SHIP · FIX · DONE · ABORT).
- **Harness stamp at start, immutable:** `harness_protocol/definition/host/adapter/started_at`.
- **Progress:** `current_step, plan_approved, fix_round, review_cycle, review_cycle_round, pr, retries{"<step>.<class>": n}`.
- **Spec link and waiting:** `mc_slugs[], unattended, waiting (owner|clarify), waiting_reason, waiting_since`.
- **Lineage:** `reviewed_sha, verified_sha, delivered_sha`.
- **Never:** agent or context ids (they do not survive a session).
- Writes go through a temp file and keep one `.bak`.

**SHA lineage:**
- Ship requires `reviewed == verified == HEAD`.
- A fix does not advance `reviewed_sha`, except a quick fix confined to the finding's lines.
- A proof failure clears `verified_sha`.
- A FIX round clears all three.

**Gates:**
- **Human:** plan approval (when auto is off), a plan-review standoff, open questions, ship (when
  auto is off or a P1/P2 is open), scope gates, caps, e2e promotion, any external write.
- **Standing auto flags** in `config.md`: `auto_approve_plans: true`, `auto_push: true`.
- Before any stop that needs the owner, `state.py wait <run> "<what>"` writes the waiting fields,
  so the autopilot pings once.

### 5.6 Spec binding and clarify parking

- `--mc` sets `mc_slugs`, which is passed to every context.
- **The router itself never reads the hub.** It starts a `mc-lookup` agent (mid-tier model),
  which reads `INDEX.md` (and obeys its status column) → `DECISIONS.md` → `tickets/<T>.md` and
  returns `ANSWER` or `NOT-COVERED` with citations.
- An unresolved fork is appended to `<hub>/tasks/<slug>/clarify/<T>.md`. **That is the only
  write into the hub.**
- **A question that changes a response field's meaning or shape is always `blocking: true`.**
  Building on an assumption there once cost a whole FIX round.
- `blocking: false` continues on `assumed:`.
- `blocking: true` sets `waiting: clarify`. Unattended runs print `WAITING-MC <T> Q<n> <path>`
  and end the turn. The hub coordinator answers and re-invokes `/build-api <T>`.
- ANSWERED blocks are authoritative. One that invalidates an approved step routes back to PLAN.

---

## 6. Agents

| Agent | Model | Effort | Tools | Role |
|---|---|---|---|---|
| planner | inherit | high | Read, Write, Edit, Bash, Grep, Glob, ToolSearch, tracker-read tools; other MCPs disallowed | `plan.md`, Revise mode, FIX-round planning |
| worker | inherit | medium | Read, Write, Edit, Bash, Grep, Glob; `disallowedTools: mcp__*` | steps, Fix mode, Rebase mode |
| quick | inherit | medium | same as worker | quick lane end to end, including ship |
| verify | inherit | medium | same | final proof (single-shot) |
| ship | inherit | medium | Read, Write, Bash, Grep, Glob | push + draft PR (single-shot) |
| plan-reviewer | strongest | medium | Read, Glob, Bash, Write | reads documents only (plan + inputs), never source |
| code-reviewer | strongest | high | Read, Grep, Glob, Bash (read-only git), Write | FULL / DELTA / QUICK diff review |
| mc-lookup | mid | medium | Read, Grep, Glob, Bash | one cited spec answer or `NOT-COVERED` |

- **Stage agent files are thin:** frontmatter plus one paragraph, "your instructions are
  `<MAIN>/.claude/skills/build-api-<stage>/SKILL.md`; read it by path." If the agent type is not
  loaded, the router falls back to `general-purpose` with the same prompt and journals it.
- **Effort history:** first "very high" everywhere, then medium everywhere except the planner and
  code reviewer (quota pressure).

**Spawn template** (foreground):

```
You are the <STAGE> context of the build-api harness for run <T>, lane <lane>.
MAIN=…  ROOT=…  RUN_DIR=…
Read <MAIN>/<skill path> and follow it, incl. its "First, read" files and AMENDMENTS.md.
You are a bounded phase context: I may continue you. Re-read from disk anything you change.
<stage inputs>
Return ONLY the report block that file specifies.
```

**Reviewer spawns get inputs only:** `ROOT · RANGE=origin/<base>...HEAD · RUN_DIR · MODE · cycle/round/report id · checks path · intent (QUICK) · prior reports`.
Never the author's reasoning.

**Continuing a context (SendMessage).**
- The router records the returned agent id in the journal's `route` entry, never in state.
- It continues with `SendMessage({to, message: "Round N: <verdict/answer> · report path · findings · settled list · re-read from disk"})`.
- It reads only the `<result>`, never the transcript.
- Reviewer continuations get only their own prior report, the fix shas and the settled list.
- If continuation fails, start a fresh context of the same role from disk and journal
  `continuation: unavailable`.

**Release points:**
- planning unit at the plan gate;
- work unit at AWAITING_SHIP;
- quick unit at its PR or an escalation;
- verify, ship and lookup are single-shot.

**No nesting (I13):** only the router spawns or messages contexts. Stages return `NEED: <stage>`
or `GATE:`.

---

## 7. Invariants (loaded in every context; amendments may sharpen them, never relax them)

| # | Rule | Why |
|---|---|---|
| I1 | **Path discipline.** Edit only under ROOT via `git -C <ROOT>` / subshell `cd`. MAIN comes from `--git-common-dir`, never `--show-toplevel`. Run-dir paths are absolute. A main-tree tripwire compares `git status --porcelain` with the snapshot. Heredocs are quoted. | A drifted cwd silently writes to the wrong tree; unquoted heredocs execute backticks |
| I2 | **Secrets no-read.** Never Read or cat the secrets file. Only scripts copy, compare, delete or source it. Bearer tokens are redacted in transcripts. | keys never enter context, logs or commits |
| I3 | **Remote belongs to CI.** No deploy, no `--remote`, local DB only. Scripts hard-refuse. | no agent-made prod or dev data mutation |
| I4 | **External writes need a standalone yes.** The tracker is read-only. Chat is pull-only, never searched. Never merge or mark ready. A failed MCP read means stop. | approval is never bundled or inferred |
| I5 | **Explicit staging.** Never `git add -A`. No harness files in commits. Revert incidental lockfile drift. Generated types change only with their config. | no leaks, no noisy diffs |
| I6 | **Test integrity.** Never weaken or skip a test, unless it guards a contract the change intentionally replaces (stated in the commit). | tests stay meaningful |
| I7 | **Never fabricate** fields, shapes or env names. A missing input means stop or ask. | invented upstream shapes ship bugs |
| I8 | **Block, don't skip.** Mark `[!]`. No "done" claim without a fresh check. Hedge words ("should", "probably") trigger a re-verify. | no claims on stale evidence |
| I9 | **Retry caps:** 2 per failure class; 2 plan-review rounds; 1 cold review + 1 earned delta per cycle; 1 re-spawn; env flakes retry once free. | bounded loops and cost |
| I10 | **Disk is truth.** Contexts are caches. A dirty tree in WORK means verify, never re-implement. | survives compaction or a crash |
| I11 | **Reviewer independence.** Cold start, artifacts only. Author narrative is an unverified claim. | no rubber-stamping |
| I12 | **Journal at required moments,** only through `journal.py`. | the scorecard parses it; audit trail |
| I13 | **No nested contexts.** The router alone sequences. | legible control flow, attributable cost |
| I14 | **Unattended-safe shell.** No inline `bash -c`. `rm "${VAR:?}"`. Multi-line shell goes in a file. | those shapes prompt even in bypass mode and stall the autopilot |

---

## 8. Verification

### 8.1 Unit checks

`check.sh --root <ROOT> --log <RUN_DIR>/logs/<step>-check-<n>.log [files]` runs `tsc --noEmit`
and vitest, targeted per step and full once on the done path. It returns only the failure class
and one line of evidence.

**A new regression test must be shown failing without the fix:** revert the fix hunk → red →
restore → green. Journal both.

### 8.2 Per-run dev server (`ensure-dev.sh --worktree <ROOT>`)

It is lazy: it starts at the first step that needs a live request.

1. Allocate a port pair from `ports.ledger` (dev ports from 8800, inspector from 9300). The
   framework defaults are left for the owner's manual runs.
2. Take a `mkdir` lock (60-second timeout) and **reserve the pair before booting**.
3. Warn if the root's secrets file differs from main's (`cmp -s`). Never auto-resync.
4. Apply local DB migrations (idempotent, including the run's own new ones).
5. Boot the dev server in the background, logging to `<ROOT>/.harness-dev.log`.
6. Health-check `GET /openapi.json`.
7. Write `<ROOT>/.harness-port` as `port inspector pid`.
8. Reuse an already-healthy server.

- Ledger line: `port \t inspector \t root \t pid \t owner-session-id` (subagents share the
  parent's session id).
- `--shutdown` (the SessionEnd hook) kills **only the ending session's** servers. Ledger lines
  survive, so a run keeps its port and DB across sessions.
- `--stop <root>` kills that root's process tree. `--gc` reaps entries whose root is gone.

It is sized for about four parallel autopilot runs.

### 8.3 E2E suite (`e2e/`, git-excluded; canonical in main, snapshot-seeded into each worktree)

```
e2e/
  README.md  run.sh  select-tags.py  coverage-map.yaml  seed.sql  vitest.config.ts
  lib/http.ts          # owns BASE_URL + bearer; specs never touch the token
  specs/*.e2e.ts       # promoted specs
  wip/<T>-*.e2e.ts     # per-ticket specs, only when the owner asks for one
```

- Vitest runs sequentially (`fileParallelism: false`) with 15s test and 30s hook timeouts. The
  unit suite never sees these files.
- Specs validate responses with the endpoint's own exported response schema.
- **Tags** go in describe titles: `[smoke]`, per-feature tags, and `[upstream]` (hits real third
  parties with dev keys; excluded by default with `-t '^(?!.*\[upstream\])'`).

**`coverage-map.yaml`:**

```yaml
areas:
  - tags: [smoke]
    match: [src/index.ts, src/app.ts, src/middleware/requestObservability*]
  - tags: [app-config, lend]
    match: [src/lib/requireFeature*, src/lib/featureAccess/**]
  - tags: [scan]
    upstream: true            # only with --include-upstream
    match: [src/clients/ScanClient*]
```

- `[smoke]` always runs.
- A changed `src/` or migration path that matches no area is listed as **unmapped**. Verify then
  adds its glob to the nearest area in main's map. That is verify's one main-tree write.

**`run.sh --root --host claude|codex [--changed-since <ref>] [--include-tags] [--include-upstream] [--spec] [--output-dir]`:**
1. Select tags from the diff.
2. Ensure the dev server.
3. **Seed the local DB** with idempotent `INSERT OR REPLACE` on dedicated fixture keys (never
   operator rows).
4. Source the bearer internally (never echoed).
5. Run vitest with `--retry=1` plus junit output. A pass only on retry = `FLAKE-PASS`.

Any `--remote` argument is refused.

**Promotion** of `wip/` specs into `specs/` is the owner's call, asked during a retro and
executed after merge.

### 8.4 Live calls (one per `api` acceptance item)

```
upstream-probe/probe.sh "http://127.0.0.1:$PORT/<path>" --bearer-var <VAR> --save <OUT>/calls/A<n>.json
```

- The script reads the variable from the root's secrets file internally and injects it through
  a mode-0600 temp header file, never argv.
- It redacts the value on every printed line and refuses secret-bearing calls to anything but
  https or localhost.
- `calls.md` records the request line, status and at most 40 body lines.
- Shape items also validate the saved body with the endpoint's response schema.
- Auth and bad-input negative calls run only when the diff touches auth or validation.

### 8.5 Contract check

`contract-diff.sh --root --out --base-ref origin/<base> [--generated]`
- Base order: an explicit URL → the **production** spec → a spec **generated from the base
  branch** in a throwaway worktree (seeded, booted, fetched, torn down).
- Writes `base.json, head.json, breaking.txt, changelog.txt`. Exit 1 = breaking.
- **Attribution rule:** production lags main because releases are manual. When the prod diff
  shows breaks or changes on routes this branch does not touch, re-run with `--generated` and
  count only what **both** runs show. The rest is main-vs-prod drift and goes in Notes only.
- An undeclared breaking change is a FAILURE (class `PLAN_DEFECT`). In the quick lane any break
  is `ESCALATE` to full.

### 8.6 By-item page (`verify/INDEX.md`)

- Header lines: `Build`, `Summary`, `How to try it`, `CHANGED`, `PROVEN BY`.
- Table: `| # | Asked | Now | Proof | Status (proven|assumed|deferred|not verified: why) | Build |`.
- Then `Contract:`, `Not verified:` and `History:` lines.
- A proof taken at another commit is "not verified".
- `verified_sha` is set only when every item is settled, specs pass, there is no undeclared
  break, and HEAD still equals `reviewed_sha`.

---

## 9. Review system

### 9.1 Plan review (strongest model; documents only)

Nine numbered checks, each citing its line or saying "OK":
1. Requirement coverage.
2. Proof per item.
3. Contract: schema, registration, error convention, client caller.
4. Data and platform: migration step and number, typegen, no remote.
5. Files and assumptions vs the evidence.
6. Consistency.
7. Open questions. On a bound run, a meaning-changing question marked non-blocking is a BLOCKER.
8. Sources. A chat **search** is a BLOCKER.
9. Sizing.

Severity is BLOCKER, SUGGESTION or NIT. A blocker names a concrete consequence.

### 9.2 Code review (strongest model, high effort)

The method asks per region:
- Which guard does neighboring code apply that this change skipped?
- How does a malformed or partial upstream response behave?
- Which old-path behaviors does a reroute drop?
- Does an aggregation or cache key collapse a distinction?
- Can a stale cache entry outlive its state?

Plus a sweep of `review-checks.md` (all checks in FULL/DELTA, triggered ones in QUICK) and a
hunt for:
- undefined, NaN or BigInt precision issues;
- schema-vs-handler drift;
- auth asymmetry between sibling endpoints;
- string-built SQL or a missing `.bind()`;
- cache writes without a TTL;
- `waitUntil` work that can throw unobserved;
- diff the plan never asked for;
- comment bloat.

**Severity:**
- **P1:** broken mainline, an unhandled 500, data loss, a security hole.
- **P2:** a real bug on an edge, failure or malformed-input path.
- **P3:** advisory with a real consequence.
- Cosmetics are not findings. Every finding needs a concrete trigger sequence.
- **Lesson floor:** a finding citing `check: RC-n` is at least P2 (`review-floor.py`).

**Report** `reports/internal-review-round<N>.md`:
- Header lines: mode, cycle, round, reviewed sha, range, checks swept.
- Verdict: `CLEAN` or `FINDINGS: n (P1 a · P2 b · P3 c)`.
- Each finding: Trigger · Impact · Evidence `file:line` · Fix.

**Earning a DELTA round:** a P1/P2 was fixed, or a fix changed executable behavior, a shared
helper, schema or error path. No delta for nits, rebuttals or docs. **A settled finding is never
re-raised.** One real P2 beats five speculative P3s.

### 9.3 Learned checklist (`review-checks.md`)

Format: `RC-<n>`, a two-sentence "If a diff <trigger>, check <question>", plus its provenance
in `notes/`. Examples (generalized):
- Upstream JSON degrades gracefully instead of 500ing.
- A replaced path keeps the old path's coverage.
- Typed upstream errors, never inline strings.
- Errors are logged before a 5xx.
- Endpoints are registered and the spec stays truthful.
- Binding changes carry regenerated types.
- Raw numeric amounts from upstreams are validated strictly (`^\d+$`).
- Outbound calls have timeouts.
- A risk gate fails to the warning branch when input is unreadable.
- A 429 or 5xx is not answered as a domain outcome.
- A shared upstream parser is not made stricter for its other callers.

**Only the retro's replay-gated lane can add a check** (§11).

### 9.4 Amendments

- An amendment is a binding skill rule not yet folded into prose. It lives in
  `skills/<name>/AMENDMENTS.md` or `agents/<name>.amendments.md`.
- Format: `- **AM-<n> (<date> · run <T> · watch: <metric>)** — rule ≤2 sentences · status: active|folded|retired|reverted`.
- At most 8 active per file. An amendment beats prose on conflict.
- Folding into prose happens only in a consolidation pass the owner approves. Entries are never
  deleted (archive file).

### 9.5 Why there is no PR review bot loop

The first design had the harness ask a PR review bot for review rounds and fix its comments. It
was removed: the bot re-posted findings that were already settled or retracted, and one PR went
through rounds of 8, 20 and 15 comments. The review budget moved to the cold internal reviewer
before the PR.

---

## 10. Ship and PR conventions

**Preconditions:**
- the router recorded ship authorization;
- `phase: AWAITING_SHIP`;
- a clean root on the recorded branch;
- `reviewed == verified == HEAD`;
- no open P1/P2;
- migration number collision with base → `BLOCKED` (ship never renumbers).

**Title and commits:**
- Title: `[<TICKET>] feat: short description`. The ticket goes first so the squash subject stays
  clean.
- Branch: `<author>/<id>-<slug>`, or the tracker's suggested branch name.
- One plan step = one commit, with the same prefix.
- **No tool attribution or co-author lines.**
- Commit output goes to a log (the pre-commit hook reruns `tsc`).

**Body** (`--body-file`, visible part ≤ ~1,500 characters):

```
## What        2–5 release-note lines
## Proof       one line per acceptance item, from the by-item page
## Contract    only on schema change: before→after fields + collapsed sample req/resp
## Migrations  only on migrations: file · what · how it is applied
## Notes       statements only: [med]/[assumed] decisions, deferrals, open P3s, e2e delta
Part of <T> | Fixes <T>
```

No test plan, checkboxes or screenshots.

**Commands:**
```
git -C <ROOT> push -u origin <branch>
gh pr create --draft --base <base> --title … --body-file …
gh pr edit <n> --add-assignee @me
```
- FIX rounds push to the same PR and refresh the body. A rebase is force-pushed with lease.
- **Draft only:** no reviewer requests, no bot tags, no ready flip, no merge. The ship return
  ends with `UNWATCHED: draft, no bot tag, no reviewer requested, never merge or deploy`.

**Handoff `## Needs you`:**
- Only `[device]`, `[product]` (after a lookup), `[approval]` or `[risk]`, else exactly
  `Nothing needs you. Good to ship.`
- Everything else goes in `## Decided for you` as statements.

---

## 11. Metrics, scorecard, retro

### 11.1 Scorecard

`task/<T>/scorecard.json`, upserted into `metrics/runs.jsonl`.

Keys: `acceptance, checks, checks_fired, decided_for_you, durations, e2e, efficiency,
fix_rounds, flaky_retries, grade, grade_reasons, harness, harness_weight_bytes, internal_review,
lane, lane_escalations, lifecycle, lineage, mc_slug, needs_you, needs_you_tags, phase,
plan_review, pr, quick_review, reviews, steps, tokens`.

- Tokens are deduped by message id and attributed per agent. Cost is a list-price estimate from
  `pricing.json`, with 5-minute and 1-hour cache writes priced separately.
- Transcripts are found through the `Detected:` line plus `sessions.txt`.
- `efficiency.timing`: `active_h` (gaps over 300s removed), `kickoff_to_pr_h`, and phase seconds
  for plan, plan_review, develop, final_review, verification, deliver.
- Anything missing degrades to null and never blocks a run.

**Grade** (mechanical, first match wins):
- `null`: no PR.
- **D:** 2+ owner code corrections, or a fix round opened by an owner-reported problem.
- **C:** a fix round, a human change request, or a plan defect after approval.
- **B:** exactly one code correction, or a post-ship CI red.
- **A:** clean.

Process critique counts toward an "attention" metric, never toward the letter.

### 11.2 Retro (owner-triggered only: `/build-api-retro <T>`)

1. Score the run. Save a weight baseline.
2. **Effect check:** for each `watching` row in `metrics/changes.jsonl`, compare its target
   metric to its baseline since it shipped.
   - Moved the right way → `kept`.
   - No movement while it added weight, or moved the wrong way → **auto-revert** (for auto-applied
     changes), or a recommendation (for owner-approved ones).
3. Retire checks with zero fires over 90 runs (at most 3 per week).
4. Mine signals, in priority order:
   1. escapes (owner code corrections, FIX rounds, PR change requests), each naming the layer
      that should have caught it;
   2. process corrections;
   3. plan defects and escalations;
   4. e2e flakes and map gaps;
   5. reviewer escapes (a finding first raised in a later round whose trigger was already
      visible in round 1).
5. Classify each: a harness gap, a personal preference (dropped), or a domain fact (goes to the
   repo guide, not a skill).

**Fix ladder:** (a) code: script, hook, parser, selftest, spec, seed → (b) a review check →
(c) prose, only after two runs. A prose rule followed by a recurrence gets replaced by (a) or
(b), never reworded.

**Lanes:**
- **Apply now** (≤3 per retro): journaled evidence, rung (a) or a domain fact, reverts in one
  move, selftest passes.
- **Proposal** `PA-<n>`: confidence = distinct runs showing the same friction. The bar is 2 for
  prose and 3 for config. Unmatched for 5 retros → `expired`, kept as a negative result.
- **Never-auto floor** (owner's yes required): permissions, safety invariants, gate semantics,
  the route table, stage order, agent tool grants, the grade rubric, the retro's own rules, e2e
  promotions.

**Replay-gated checks.** A candidate is replayed against the last ~5 shipped PR diffs. It must
fire on its origin PR and stay quiet (or be right) elsewhere. One sharpen-and-replay is allowed,
else it is dropped.

**Weekly release:** at most one batch of changes per ISO week, except fixes for broken scripts
and safety.

**No net growth:** `harness-weight.py --baseline` exits 1 if runtime bytes, or any unit's
mandated-read bytes (from `loading-index.md`), grew. New text must be paid for by moving old text
into `notes/`.

**Change ledger row:**
`{id, date, run, tier, files[], change, rung, signal, target_metric, direction, baseline, status: watching, watch_until_runs: 3, runs_observed, outcome}`.
Target metrics: `one_shot, escape_rate, requirement_fidelity, attention, tokens, wall_clock, check_first_try, flake_burden, harness_weight`.

**Loading index** (`config/loading-index.md`) lists exactly which files each unit reads before
work and on which trigger. Each skill's "First, read" line must match its row.

---

## 12. Setting it up on a new machine

1. **Tooling:** Node 22, pnpm (pinned in `packageManager`), the worker CLI (devDependency),
   authenticated `gh`, `oasdiff`, python3, and the tracker's MCP
   server.
2. Clone and run `pnpm install` (git hooks install through `prepare`).
3. Put the dev secrets file in the **main checkout** from the team vault. The harness scripts
   also need the API bearer variable there.
4. Apply local migrations once (`ensure-dev` also does it per worktree).
5. Restore the harness files from the hub backup (they are not in git).
6. Add the exclude list to `.git/info/exclude`: `task/`, `.worktrees/`, `e2e/`, `local/`,
   `.harness-port`, `.harness-dev.log`, `.claude/skills/build-api*/`, `.claude/agents/build-api-*.md`,
   `.claude/scripts/build-api-*`, `.claude/build-api-harness/`, the Codex adapter paths.
7. Create `.claude/settings.local.json` (§3).
8. Install the user-level no-inline-shell hook.
9. Run `/build-api-probe`. It checks single-root, a worktree add/seed round trip, the dev-server
   lifecycle on a throwaway root (ledger, migrations, health, shutdown, gc), that the remote
   guard refuses, and that required tools exist. It reports PASS or FAIL per item.
10. **Optional Codex side:** `.codex/config.toml` (hooks on, agents enabled, ≤3 threads,
    writable root on the hub's tasks dir), `.codex/hooks.json` (a secret guard on shell and patch
    tools + SessionEnd shutdown) and `.codex/agents/*.toml`. A codex-sync skill audits parity
    against a contract.

---

## 13. Gotchas worth stealing

- `git rev-parse --show-toplevel` lies once the cwd drifts into a worktree. Derive MAIN from
  `--git-common-dir`.
- Unquoted heredocs corrupt journal entries. Use `<<'EOF'` or a single writer script.
- Default dev ports collide across parallel runs. Use a locked ledger, reserve before boot, and
  stamp each line with the owner session.
- If local DB state lives under the cwd, worktrees are isolated for free. In-place runs must never
  boot a server.
- Production lags main. Cross-check a prod contract diff against a base generated from main
  before blaming the branch.
- PR review bots re-raise settled findings. A cold internal reviewer with a "settled list" is
  cheaper and quieter.
- A meaning-changing spec question answered by assumption costs a full FIX round. Make it
  blocking.
- Bypass mode still prompts on `bash -c` and `rm $VAR`.
- Plugin skill listings cost tokens in every context. Disable unused plugins per repo.
- The statusline cannot key off the cwd (always main). Key it off a byte-stable router announce
  line.
- Squash merges make branches non-ancestors. Use `gh pr view` → MERGED before deleting a branch.
- Worktrees lack the secrets file. Copy and compare it inside scripts, warn on drift, never
  auto-resync.
- **Decide one policy on calling upstreams.** The repo guide says "don't curl upstreams", while
  the harness's probe calls them on purpose with the key held inside a script. Pick one.
- Keep harness docs in sync with repo reality (lint stack, workflow names, effort pins). Drift
  there misleads every run.

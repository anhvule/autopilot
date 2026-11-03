# Agent Harness Blueprint: a multi-repo planning hub, per-repo build harnesses, and a ticket autopilot

> **For the reading agent.** This document describes one engineer's working Claude Code setup.
> Use it as a reference design that you adapt to your own owner's stack. It is not a
> drop-in install. All secrets, real paths, hostnames, org names and people have been removed.
> Repo names are generic (`ios-app`, `api-repo`, `backend-b`, `backend-c` and so on).
> Each section says **what** the piece is, **why** it exists (usually a past failure), and
> **how** it works, so you can rebuild the idea with different tools.
>
> **Companion deep dives (same folder):** `ios-harness-deep-dive.md` (staged `build-ios` +
> goal-first `north-ios`, full stack and setup) and `api-harness-deep-dive.md` (backend API
> harness). Read this overview first.
>
> Read §1–§3 first for the whole picture. §4–§7 cover the moving parts. §8–§10 are the
> safety, learning and adoption guides.

---

## 0. TL;DR

- **One planning hub repo** ("mission control", prefix `mc-`, router command `/mc`). It holds
  the repo registry, task folders, the spec and ticket contracts, a knowledge base ("second
  brain") and the autopilot. It **never builds tickets itself.**
- **One build harness per product repo** (`/build-ios`, `/build-api`, `/build-b`,
  `/build-c`). Each takes one ticket, works in its own git worktree, proves the work, opens a
  **draft PR**, and writes a handoff. The harnesses live only on the local machine (git-excluded)
  and are backed up into the hub.
- **A spec link joins them.** The hub writes ticket contracts to `tasks/<slug>/`. A build run
  started with `--mc <slug>` reads them. Questions it cannot answer go into
  `tasks/<slug>/clarify/<TICKET>.md`. The hub answers them from cited sources, or escalates to
  the human.
- **A Linear autopilot** polls for tickets the owner flagged, starts the right harness in its own
  terminal tab, wakes a hub "coordinator" when a run parks a question, pings the owner only when
  needed, and cleans up after merge. An optional **auto-merge chain** builds a flag-gated
  feature ticket by ticket and merges each PR itself.
- **Disk is the memory.** Every task and run has state files. A fresh session resumes from them,
  never from the old conversation.
- **Rules become code.** Checkers, hooks and scripts that exit non-zero hold. Prose drifts.
  Every harness has a retro loop that turns repeat misses into code first.

---

## 1. The big picture

```
                        ┌─────────────────────────────────────────────┐
   Owner (chat) ───────▶│  HUB  (mission-control, /mc)                │
                        │  registry · tasks/<slug>/ · knowledge/      │
                        │  spec → PRD → ticket contracts → review     │
                        │  /mc clarify answers parked questions       │
                        └──────┬───────────────────────▲──────────────┘
          kickoff pointer:     │ /build-x T --mc slug  │ clarify/<T>.md (only write path back)
          or autopilot         ▼                       │
   ┌───────────────┐   ┌───────────────┐   ┌───────────────┐   ┌───────────────┐
   │ /build-ios    │   │ /build-api    │   │ /build-b      │   │ /build-c      │
   │ ios-app repo  │   │ api-repo      │   │ backend-b     │   │ backend-c     │
   │ worktree→PR   │   │ worktree→PR   │   │ worktree→PR   │   │ worktree→PR   │
   └──────▲────────┘   └──────▲────────┘   └──────▲────────┘   └──────▲────────┘
          │  tab per ticket   │                   │                   │
   ┌──────┴───────────────────┴───────────────────┴───────────────────┴──────┐
   │ AUTOPILOT loop (python, in a terminal multiplexer tab)                  │
   │ polls Linear for flagged tickets → dispatch → watch → ping → cleanup    │
   │ wakes an "mc · <slug>" coordinator tab when a run parks a question      │
   └─────────────────────────────────────────────────────────────────────────┘
```

**Division of labor**

| Layer | Owns | Never does |
|---|---|---|
| Hub (`/mc`) | the spec, decisions, ticket contracts, cross-repo investigation, the knowledge base, answering parked questions | build-and-ship ticket work; writing into a build harness during a task |
| Build harness | one ticket → worktree → code → proof → review → draft PR → handoff | write anywhere in the hub except `clarify/<T>.md`; merge; mark a PR ready |
| Autopilot | pickup, dispatch, watching, pings, coordinator wake-up, cleanup, chain merges | decide product questions; write to Linear beyond one status move |
| Owner | product calls, approvals, device tests, risk acceptance | answering questions a source already settles |

---

## 2. The stack

| Piece | Used for |
|---|---|
| Claude Code (CLI + desktop app) | main agent host; skills, subagents, hooks, statusline |
| OpenAI Codex CLI (optional second host) | the same harnesses via thin adapters (`$skill` instead of `/skill`) when Claude quota runs low |
| Herdr (a terminal multiplexer for coding agents) | one tab per autopilot run; the CLI starts agents, reads their status and sends prompts |
| Linear | ticket source; the "flag" lives in the ticket description |
| GitHub + `gh` CLI | draft PRs, merge checks, auto-merge |
| Python 3 + bash | every checker, the autopilot loop, backups |
| Obsidian (optional) | to browse the knowledge base as a graph; plain Markdown works too |
| MCP connectors | Figma (designs), Linear, Slack (pull-only), Grafana/ClickHouse (prod analytics), Notion, meeting notes |
| XcodeBuildMCP / simulator tools | iOS builds and UI proof (the iOS harness only) |
| Docker (via Colima) | backend integration tiers |
| macOS Keychain | the autopilot's Linear API key (never in a file) |

Models: the main session's model is the owner's manual pick. **Subagents pin their own model
and effort** in their frontmatter: a cheap model for triage and sweeps, a mid model for
cataloging and lookups, the strongest model for critics and code review.

---

## 3. Directory layout of the hub

```
mission-control/
  CLAUDE.md          # ≤ ~60 lines: a routing map, not a manual (loads every session)
  AGENTS.md          # the same for Codex
  README.md          # stable "what is here" map
  config.md          # RUNTIME SOURCE OF TRUTH: repo registry + worktree/cleanup/task contracts
  conventions.md     # behavioral contract (13 numbered rules, §8 below)
  HARNESS-STATE.md   # moving state, newest first (read before changing the harness)
  CHANGELOG.md       # every harness change, dated
  PROPOSAL.md        # founding design (archival)
  mc-lessons.md      # checks learned from past spec misses (retro-managed table)
  .claude/
    settings.json    # additionalDirectories = every registry repo; plugins; denies; statusline
    skills/mc/SKILL.md + references/*.md   # router + progressive-disclosure references
    skills/...       # other hub skills (ship, backups, dashboards, prod investigation…)
    agents/mc-*.md   # pinned-model subagents
    scripts/mc-*.{sh,py} + test_*.py       # every rule that matters is a script with tests
  autopilot/         # mc-autopilot.py, config.toml, selftest.py, state/ (git-ignored)
  knowledge/         # second brain (systems/ features/ decisions/ glossary.md index.md)
  backups/           # committed snapshots of the git-excluded build harnesses
  metrics/           # score sheets (jsonl) — committed
  tasks/             # git-ignored: one folder per task
  .worktrees/        # git-ignored: <slug>/<repo>/ worktrees for hub-made changes
```

**Key design choices**

- `CLAUDE.md` stays tiny. Detail lives in `config.md` and the skill's `references/`, read only
  when needed. Each skill description costs context in every session, so a new skill needs a
  reason to exist.
- Sibling repos are reachable through `permissions.additionalDirectories` in settings, **not**
  the `--add-dir` flag. The flag would also import those repos' `.claude/skills/`.
- The hub is its own git repo with a private remote. Every harness change is committed at a
  natural boundary with explicit staging (never `git add -A`), so history is the revert path.

---

## 4. The hub (`/mc`)

### 4.1 Repo registry (`config.md` § Repos)

One table row per repo. The agent reads the row before working in that repo.

| column | meaning |
|---|---|
| repo | short name, used everywhere (sources cite `<repo>:<path>@<sha>`) |
| path | local checkout |
| role | what it is, how it is deployed, who calls it, gotchas in one paragraph |
| guides | files to read before working there (`CLAUDE.md`, `AGENTS.md`, `README.md`…) |
| base | base branch |
| branch prefix | e.g. `<user>/api-`, `feat/`, ticket-derived |
| PR notes | title format, body sections, draft-first, review bot rules, "investigate-only so far" |

Plus a per-repo **extras** section for hard quirks. Examples from real rows, generalized:
- "The dev server defaults to one port; parallel worktrees collide, so pass `--port`."
- "The secrets file is untracked and on the deny-list; copy it, never read it."
- "Migrations are forward-only and not applied by deploys; never run remote migrations from a session."
- "`node_modules` is not hoisted into workspaces, so a fresh worktree runs nothing; clone it with copy-on-write."
- "The e2e teardown wipes a shared fixed-port Docker stack, so concurrent runs destroy each other."

Adding a repo = one registry row + one `additionalDirectories` entry. About 20 repos are
registered. Most are "investigate-only": the hub reads them as backends or reference
implementations.

### 4.2 Tasks

Everything runs as a task in `tasks/<slug>/`. The slug is kebab-case, ≤4 words, picked by the
router (never ask the human to name it), and contains **no ticket ids**, because Linear turns
them into links.

`/mc <anything>` runs `mc-find.py "<the whole ask>"`. It ranks existing tasks by owned ticket
ids, shared links, slug likeness and words, and prints one of:
- `RESUME <slug>`
- `ASK <a> <b>` (one multiple-choice question, plus "new task")
- `NEW`

The human never has to remember slugs.

Base files: `inputs.md` (the ask verbatim, append-only) · `state.yaml` · `journal.md` (dated
found/decided/blocked/fixed/shipped entries) · `findings.md` · `plan.md` · `report.html` (the
page the human reads).

`state.yaml`: `kind` (investigate|change) · `status` (INVESTIGATE · REPORTED · PLAN · WORK ·
SHIPPED · CLEANED) · `repos[]` · `worktrees[]` · `pr` · dates only.

**Resume order:** `state.yaml` → `INDEX.md` → `DECISIONS.md` → journal tail → only the files
INDEX routes to. Never sweep the folder by modification time. When the journal and `stage:`
disagree, the journal wins: fix the field and say so.

### 4.3 Sizes: the router picks one

| Ask | Size | What happens |
|---|---|---|
| a question a few reads settle | answer | inline answer with citations, journal it |
| why does X happen / how does Y work | investigate | pull repos, read, `findings.md` with `file:line` citations |
| how should we build X across services | design | `design.md` with options as ADRs, critics, one ask |
| build a feature (becomes several tickets) | spec | the pipeline in §4.4 |
| a small change the hub makes itself | change | worktree → edit → draft PR |
| parked build-run questions | clarify | §5.3 |

The router says the size in one line, so the human can redirect.

### 4.4 Spec pipeline: feature → ticket contracts

Goal: **ticket contracts a build run can finish without asking anyone.**

Stages: `SCOPE → INVESTIGATE → ASK → TICKETS → READY`. The human is stopped at most twice: a
scope check only when the goal is truly unclear, and **one batch of product questions**.
An "unattended" mode never stops: assumptions go in `brief.md`, and leftover questions end the
run at `stage: ASK`.

1. **SCOPE.** Read every source the human linked (threads, docs, tickets, Figma). Read the
   knowledge base. Build a **repo map**: each repo's role is `reference` (already ships it, e.g.
   the web app), `backend` (serves the data or action) or `client` (where tickets land). Write
   `brief.md` for the subagents.
2. **INVESTIGATE.** Pull each repo once and record `repo@sha`. Dispatch in parallel, in the
   background:
   - `mc-repo-reader`, one per repo, writes `findings/<repo>.md` with `file:line@sha` and the
     "backend reality" rows.
   - `mc-figma-cataloger`, one per Figma shard, writes `findings/figma-<shard>.md` (purpose,
     data shown, navigation, variants, data checklist) plus PNGs.
   - `mc-sweeper` collects shared threads, docs and PR history into `findings/sweep.md`.
   - Upstream payloads are captured raw into `probes/` by a probe skill that uses dev keys
     without ever printing them.

   Figma enumeration is deterministic and runs inline: metadata XML → grep/awk for top-level
   frames and sections → `figma/shards.md`.
3. **SYNTHESIZE** into `findings/synthesis.md`:
   - **Coverage matrix:** screen ↔ data ↔ backend status (HAVE/PARTIAL/MISSING) ↔ reference
     behavior.
   - **Product question hunt:** error, expiry and retry states, which amount or token is shown,
     empty and partial data, limits, offline. Each has options and a recommended default.
   - **Lenses** fire on fixed triggers (§4.6).
   - **Lessons:** apply every row of `mc-lessons.md` and log the ones that fired.
   - Forks the sources settle go to `DECISIONS.md` with a source.
4. **ASK.** All product questions in one exchange (multiple choice, recommended option first,
   each question self-contained). Each answer becomes a `DECISIONS.md` row with
   `source: owner <date>`.
5. **TICKETS.**
   - Shapes another team builds or serves go in `contracts/<name>.md` and get the break-it
     review (§4.5).
   - Write `PRD.md`, `tickets/README.md` (waves) and `tickets/<T>.md` (contract, §4.7).
   - Write `INDEX.md` and complete `DECISIONS.md`.
6. **COLD READ.** One `mc-cold-reader` per ticket reads it exactly as the builder will and lists
   every question it would ask. Fix the contract and re-run until the result is `0 questions`.
7. **READY.** `mc-spec-check.py <slug>` exits 0. Write `report.html`. Then, each on its own
   explicit yes: create the Linear tickets (depends-on → `blockedBy`) and the kickoffs.

**Frozen file names** (build runs navigate by them):

```
tasks/<slug>/
  INDEX.md        # "I need X → read file § section" + a STATUS column marking superseded files
  PRD.md  DECISIONS.md (append-only, every row sourced)  brief.md  questions.md  report.html
  findings/<repo>.md  figma-<shard>.md  sweep.md  synthesis.md  lens-<lens>.md  critic-<stance>-<doc>.md
  contracts/<name>.md   design.md   probes/   figma/
  tickets/README.md  tickets/<T>.md
  clarify/<T>.md   # written by build runs only
  mc-events.jsonl  # structured events for scoring and retro
```

`INDEX.md`'s status column is load-bearing. A superseded findings file is worse than a missing
one, because a build run will read it and believe it.

### 4.5 Break-it review (nothing leaves the hub unreviewed)

Friendly reviews (cold reader, lenses) ask "can I build this?". This one asks "is it true, and
what breaks?".

- Any contract or design that changes a route, table, stored state, push or screen another team
  owns must carry four **claim tables**:
  - states × events and failures
  - callers of everything it changes
  - partner behavior
  - prod data it relies on (row counts with their source)
- `mc-review.py start` snapshots and hashes the doc. Two `mc-critic` agents (strongest model,
  high effort) try to break it from two stances:
  - **owner:** the backend owner who gets paged when it breaks
  - **partner:** the integration engineer reading their own docs and live behavior
- Every critic row gets a disposition: `fixed` · `asked` (a product question) ·
  `rejected <reason>` · `handed <role>` (the other team's fix; the human decides the hand-off).
- `mc-review.py check` must exit 0 before the doc is shared, frozen, ticketed or kicked off.
  Any later edit reopens the review, unless it is accepted with a recorded "changes no rule"
  reason.
- **Review kit:** when sharing with an owner, the script writes one paste for *their* agent:
  the open questions grouped as prod queries, the handed findings, read-only rules, an answer
  table, and the whole contract to try to break.
- Any hole found *after* the doc left the hub is logged as a `review-gap` event (who found it,
  when, cause kind) **before** editing the doc. The retro counts these.

Why: a contract once went to a backend owner with lenses only, and their agent found ten real
holes. Thirteen of sixteen gaps in another feature surfaced during build or after merge.

### 4.6 Lenses (fixed triggers, not taste)

| The spec… | Lens |
|---|---|
| moves money, touches KYC/card/bank/identity/keys/signing | security + privacy |
| adds or changes an endpoint, webhook, upstream call or service | security (+ API Top 10) |
| stores, sends or logs personal data | privacy |
| adds or changes a screen or multi-step flow | analytics (writes the tracking plan) |

One `mc-lens-reviewer` per lens writes `findings/lens-<lens>.md` with at most 15 rows.

- Every row has evidence (`file:line@sha`, a doc section, or "unverified").
- **Disprove first:** a finding the code already covers is dropped.
- No generic advice.

The hub sets each row's disposition: `ticket <T>` (becomes an acceptance item), `asked`,
`ask <role>`, `rejected` (the reason goes in DECISIONS) or `n/a`. The checker fails while any
row is undecided. The security lens uses the OWASP security-skills plugin.

### 4.7 Ticket contract (v2)

```markdown
# <T> — <title>
Repo: <registry repo> · Harness: /build-ios | /build-api | … · Size: S|M|L
Depends on: <T> | none · Flag: <name, default off> | none · Merge: auto | manual

## Goal            2–3 lines: what a user or client can do once this ships
## Acceptance      numbered; each item checkable by ONE proof
## Backend reality | Needs | Served by (repo · route) | HAVE / PARTIAL / MISSING → <T> | file:line@sha or probes/ |
## Verify          one row per acceptance item: sim | unit | mock:<scenario> | tx | device by owner | static
                   (+ "mock-only — real proof owed by <integration T>" when any row is mock)
## Decisions applied   one line each → DECISIONS.md #n
## Design          Figma node ids, png paths, states, copy source (UI tickets)
## Tracking        | event | fires when | properties | answers |  (required for screen tickets)
## Touches         every existing file it may edit (required for auto-merge tickets)
## Out of scope
## Open            must say "none" before ready
```

Rules worth copying:
- Every field a screen shows and every action it takes has a backend reality row.
- **Decide device-only proofs at spec time.** A value-moving tap (Buy, Send, Sign) on a real flow
  is never a simulator proof. The iOS harness has a hook that refuses such taps.
- **Never pin a simulator model** in a contract. Builders use whatever slot they claim, and a
  missing device makes them stop.
- No people's names; name teams or roles.

**Auto-merge tickets** (no human review) carry the safety a reviewer would have given:
- a default-off flag
- a last acceptance item "**Prod safety (flag off)**" proven by a unit test
- `## Touches`
- the mock-only line

The integration ticket (real backend, device proof) is never in an auto-merge chain.

### 4.8 Ticket breakdown for agents (not for humans)

One ticket = one harness run = one PR, with a large fixed cost per run. Measured medians:
- iOS: about 1 hour of plan + verify overhead and about 1 hour of develop.
- API: about 30 minutes total.

So:
- **Floor (merge):** a ticket that proves nothing visible alone (a model, a flag, a client with
  no caller), polish on a screen another ticket touches, or the same files as another ticket.
- **Ceiling (split):** spans two repos (always split by repo), two flows a user reaches
  separately, half can ship while the other half waits, two device-proof phases, or more than
  ~3 modules.
- **Waves:** W1 is a shared foundation only if one is needed. W2 is parallel slices on disjoint
  files, sized to the autopilot's per-repo caps. W3 is integration (real backend and device
  proof).
- **Client and backend run in parallel.** Settle the API shape first; the client builds against a
  mock.
- `Depends on` = a real blocker only (code not on base yet that cannot be mocked).

`mc-spec-check.py` checks wave consistency and no same-wave `Touches` overlap.

### 4.9 Hub subagents

| Agent | Model tier · effort | Job → output |
|---|---|---|
| repo-reader | strong · medium | one repo as reference or backend → `findings/<repo>.md` |
| figma-cataloger | mid · medium | one Figma shard → catalog + PNGs |
| sweeper | mid · low | linked threads, docs, PR history → `sweep.md` (no analysis) |
| lens-reviewer | mid · medium | one lens → `lens-<lens>.md` |
| critic | strong · high | break one contract/design from one stance |
| cold-reader | mid · medium | read one ticket as the builder → questions only |
| lookup | mid · medium | settle ONE question from settled sources, or `NOT-SETTLED` |
| brain-keeper | strong · medium | draft/update/re-verify knowledge pages |
| intake-triage | cheap · low | a day of chat → the few threads worth opening |
| intake-extractor | mid · medium | one source → labeled candidate facts |

Pattern: spawn independent agents **in one message, in the background**. Each writes its own
file and returns a short summary. **The main session keeps the judgment**: scope, synthesis,
contracts, answers. Tool allowlists hide MCP tools from agents unless listed.

### 4.10 "Read this" box: every deliverable opens with it

```
**Read this**
What: ≤3 lines: what we found / what we build
Review: owner + partner, n fixed, m rejected, k asked | NOT DONE — do not share
Needs you: numbered; each with context, recommendation, one concrete question
           | Nothing needs you — <findings are final | tickets are ready>.
```

"Needs you" holds only a decision no source settles, an approval that belongs to the human, a
device step, or a risk to accept. "Confirm my recommendation" is never an item: decide it and say
so.

---

## 5. Spec link and clarify exchange (hub ↔ build harnesses)

### 5.1 Handoff

- Kickoffs are **pointers**, not restated specs:
  `/build-api T-86 --mc vault-deposit — title this session "T-86 · vault deposit quote"`.
- The child records `mc_slugs:` in its run state and re-reads the hub folder from disk at every
  stage, in this order: `INDEX.md` → `DECISIONS.md` → `tickets/<T>.md` → only what INDEX routes to.
- A kickoff always has a ticket id or `--adhoc <slug>`. Harnesses refuse to invent a slug.
- Session-title clause: `<TICKET> · <3–5 words from the ticket title>`. The same ticket always
  gets the same title, so a resume rejoins its session name.
- Access: each child lists the hub's `tasks/` in its local `additionalDirectories`. Its write
  scope there is exactly `tasks/<slug>/clarify/**`. This is a rule, not a permission boundary.

### 5.2 Clarify file format (a grep contract)

`tasks/<slug>/clarify/<TICKET>.md`, one per child run:

```
## Q3
status: OPEN            # OPEN → ANSWERED | NEEDS-OWNER
blocking: true          # false ⇒ the run continued on `assumed:`
asked: <date> (<stage>)
context: <the fork, what was read, why the sweep came back silent>
options: A … / B …
assumed: <required when blocking: false>
answer: · source: · answered:          # source is mandatory
answered_by: mc | owner · cause: spec-said | backend | product | design | tooling | code
```

`status:` at line start is the contract. The hub globs `tasks/*/clarify/*.md`, so there is no
inbox index to drift.

### 5.3 Who answers what

- The hub answers **only from settled sources**, with a citation: DECISIONS, earlier answered
  blocks, the ticket contract, the non-superseded PRD, code at the pulled sha.
- **A "likely" in a findings file never settles a product call.** The hub once did that, the
  owner reversed both answers, and the shipped code had to change.
- No citation → `NEEDS-OWNER`, batched into one question.
- Durable answers are promoted to `DECISIONS.md`, so the next ticket inherits them.
- The hub **never answers approval gates** (plan approval, device test, ship, external writes).
- A question on a ticket that already merged is closed from the merged code.

---

## 6. The build harnesses (one per repo)

### 6.1 What all of them share

- **Local-only.** Skills, agents, scripts and run folders are hidden by `.git/info/exclude`.
  They are never committed to the team repo. The hub snapshots them (§8.3).
- **Run folder** `task/<T>/` in the main checkout: `inputs.md` (verbatim) · `state.yaml` (flat
  keys) · `plan.md` or `intent.md` · `journal.md` · `reports/` · `verify/` · `logs/`.
- **One ticket = one worktree.** Edits only under the worktree via `git -C <root>`.
  - Find MAIN from the parent of `git rev-parse --git-common-dir`, never `--show-toplevel`, which
    silently returns the worktree once the shell has drifted into it.
  - A **main-tree tripwire** compares `git status --porcelain` with a snapshot at each checkpoint.
    New dirt in main means an edit missed the worktree.
- **Delivery stops at a draft PR.** No ready-for-review, no merge, no reviewer requests. The only
  allowed force-push is `--force-with-lease=<ref>:<expected-oid>` after a rebase the owner asked
  for.
- **Independent review.** The author never reviews its own work. The reviewer starts cold with
  only the root, the diff range and the run folder.
- **One handoff file** ends every run:
  - `## Needs you`: only `[device]`, `[product]`, `[approval]` or `[risk]` items, else
    "Nothing needs you. Good to ship."
  - `## Decided for you`: statements, never questions.

  `handoff-check.py` enforces the shape. It was added after 62 follow-up questions over 15 runs,
  about half of them avoidable.
- **Machine-readable waiting.** Any stop for the human writes `waiting: owner`,
  `waiting_reason`, `waiting_since` through a script, so the autopilot can ping. This was added
  after a run sat 31 hours at its ship gate unseen.
- **`--unattended`:** spec questions go to the clarify file, never to a dialog. A blocking
  question prints `WAITING-MC <T> Q<n> <path>`, sets `waiting: clarify` and ends the turn.
- **Cost accounting:** a shared `pricing.json` (list-price equivalents, used to measure quota).
  Token scripts dedupe by message id and attribute cost per subagent.
- **Shell rules learned the hard way:**
  - Write journal text with quoted heredocs (`<<'EOF'`).
  - Quote zsh globs.
  - Avoid inline `sh -c '…'` and unguarded `rm $VAR`. Both trigger approval prompts even in
    bypass mode, which stalls unattended runs.
  - Never `find /` or `find ~` (macOS privacy prompt).
- **Dual host:** a shared protocol file defines behavior. Claude and Codex adapters translate
  only the tools, and a parity audit runs after each change.

### 6.2 iOS harness (the most mature; the reference design)

`/build-ios <T> [--quick|--full] [--mc <slug>] [--unattended]`

- **Thin router.** The main session only routes. A PreToolUse hook (`router-guard`) blocks it
  from reading diffs, logs, images or task output. All heavy work runs in foreground subagents.
- **Lanes,** picked from `inputs.md` without reading code:
  - **quick:** one surface, three sentences, no open question. One agent does intent →
    implement → build → prove → demo review → one independent review → draft PR.
  - **deep quick:** money display, auth gating, or transaction UI in ≤ ~150 lines. It adds a
    deep-contract checklist and a dual-lens review.
  - A quick worker that finds more work returns `ESCALATE` and the router re-plans as full,
    without asking.
  - **full:** PLAN (2–6 acceptance items mapped to steps, plan review for deep contracts) →
    BATCH (implement → build → focused review → fixes) → FINAL dual-lens review → VERIFY once on
    the final candidate → DELIVER. A batch checkpoint state machine makes resume safe.
- **Proof:**
  - Items A1–An each have one method: `static|unit|sim|mock|api|tx`.
  - The verify index renderer exits non-zero until every item has a row on the latest build.
  - A proof on a different build or device is "not verified".
  - `--affected` re-proves only the items a fix touched.
  - Missing device proof is disclosed as `not verified: <reason>`, never relabeled.
- **Subagents:** stage worker · quick worker · plan-reviewer (strong) · code-reviewer (strong,
  high) · fresh-eyes reviewer (cold diff only, tries to break it) · demo-reviewer (reads the
  verify page as the human will) · design-reviewer (screenshot + accessibility geometry vs a
  Figma delta-spec) · figma-investigator · ui-probe (drives the simulator) · build-verifier
  (triages build logs) · lookup (spec questions).
- **Review:** quick lane = one pass. Full lane = dual-lens → delta → a third round only for
  unresolved P1/P2. A P3 never opens a round.
  - **Lesson floor:** a script raises any finding that cites a learned check to at least P2. A
    replay showed 9 of 13 lesson-caught bugs had been filed as non-blocking.
  - Final review runs *before* verify: 218 review corrections vs 16 from the simulator over 59
    runs.
- **Simulator infrastructure:**
  - A pool of warm "slot" worktrees, each with its own DerivedData, packages and simulator,
    claimed by a locked allocator with leases.
  - A build that runs 0 tests counts as a failure.
  - A **tap guard** hook reads the live UI tree and refuses value-moving taps unless a `tx`
    proof was armed. It was added after a mis-tap fired a real transaction on a test wallet.
  - A mock HTTP backend with scenario packs supports `mock` proofs for flag-gated features built
    before their backend exists.
- **PR body:** `## What`, `## Proof` (one line per item), `## Notes`. Proven screenshots are
  uploaded, and a UI diff with no screenshot fails a gate.

**Goal-first variant ("north").** It replaces the staged pipeline with one ~1,700-word skill:
- a goal
- hard limits (slot claim, tap guard, draft-only, explicit staging, hub folder read-only except
  clarify)
- a tools menu (reuses the same scripts and agents)
- ~12 one-line "lessons that cost the most"
- **"done means" as code:** `done.py` exits 0 only when build and tests pass on the final clean
  tree, every item has evidence, risk areas have non-static proof, design review says MATCH, the
  latest review covers HEAD with no open P1/P2, and the draft PR exists with `## Proof`.

The run picks its own route and depth. Try this shape if you want less process and stronger
models.

### 6.3 API harness

- **Invariant:** one ticket = one worktree = one dev server on a ledger-assigned port = one local
  DB = one run folder. A SessionEnd hook kills only its own servers.
- **Lane by consequence test** ("what would a client, a user's funds or stored data suffer if
  this were wrong?"), computed by a script so the reason and the lane cannot disagree:
  - **full:** public schema, migration, auth or keys, value transfer, user-data caching.
  - **quick:** one module, three sentences, no question.
  - **standard:** everything else.
- **Flow:** planner ⇄ plan-reviewer → plan gate → worker ⇄ code-reviewer (one full pass + at
  most one delta) → verify → ship → handoff. Agent contexts are continued with SendMessage
  inside a unit. Subagents never spawn subagents.
- **14 invariants** loaded in every context: path discipline, the secrets no-read contract,
  remote belongs to CI (no deploys or remote migrations), external writes need a yes, explicit
  staging, test integrity, never fabricate, block don't skip, retry caps, disk is truth, reviewer
  independence, journal moments, no nested contexts, unattended-safe shell.
- **Verify:**
  - vitest e2e against the live local dev server with a seeded DB, tag-selected from the diff
    via `coverage-map.yaml`.
  - One live call per acceptance item, with auth headers redacted.
  - An OpenAPI diff against a spec built from the base branch, so the branch's change is
    separated from main-vs-prod drift.
  - New e2e specs start in `wip/` and are promoted only through the retro.

### 6.4 Two smaller backend harnesses: the lighter shape

About a tenth of the iOS harness. One session does everything except code review:
intake → worktree → plan gate (auto-approvable, but always stops for ambiguity or destructive DB
changes) → work → one cold reviewer (strong, high; round 3 only if round 2's fixes changed
code) → **check ladder** → ship → handoff.

| Tier | What | When |
|---|---|---|
| T0 | typecheck, lint | always |
| T1 | unit | always |
| T2 | e2e (Docker) | API source changed |
| T3 | background-job tests (Docker) | worker or job code changed |
| T4 | schema-drift check | schema or migrations changed |
| T5 | live: the worktree API against staging, with locally minted test tokens | the contract has a `## Live checks` table |

Hard-won details:
- **Known-red tests:** a failure that also fails on clean main reads PASS-KNOWN-RED only when it
  matches the same test id and normalized error signature, touches no watched paths, and the
  proof is under 7 days old. Otherwise the ladder proves it in a throwaway baseline worktree.
- **Shared-DB tests:** when a repo's e2e setup wipes tables on one shared DB, parallel test files
  destroy each other's fixtures (most of the suite failed). The harness forces serial files in code.
- **Docker tiers serialize** on a kernel `flock` the test process inherits (no stale PID files).
  A Colima idle reaper stops the VM 10 minutes after the last run.
- **A repo with no CI tests:** the ladder is the only gate.
  - "0 tests ran" is not a pass, because integration tests skip silently without a DB URL. Count
    passed tests against the baseline.
  - One DB container with one database per worktree means no lock is needed.
  - A tier that cannot run (a missing private package) is reported BLOCKED, never skipped.
- **PR body** `## Summary` + `## Production impact` (who is affected, migration, deploy
  prerequisites) and a last line `Closes <T>`, because the tracker links only on that keyword.

---

## 7. The Linear autopilot

### 7.1 The flag (in the ticket, not a label or comment)

Labels are shared with the team, and comments notify every subscriber. So the flag is a
notes block at the **end of the ticket description**:

```
Owner's notes
- agent: ready          # ready | hold | retry
- mc: new-checkout      # hub task slug whose spec the run reads (never guessed; refused if missing)
- repo: backend-b       # when the Linear team does not route it
- ai: claude            # optional per-ticket host override
```

When the owner says "mark T agent ready", the hub first runs `mc-spec-check.py --ticket T`
(must exit 0), then writes the block. That sentence is the owner's yes for this one edit.

### 7.2 Who can start a run (checked every pass, every 5 minutes)

1. Assigned to the owner, not completed or canceled.
2. Notes say `ready` (or `retry`, with the description changed since the last attempt).
3. **The last description edit was the owner's,** judged by the history's description editors,
   not the event actor. A teammate's edit starts nothing and pings once.
4. It routes to a repo: `repo:` line → Linear team → ticket prefix.
5. **Nothing blocks it:** every Linear "blocked by" ticket is merged, or sits in a configured
   unblock state.
6. The repo is under its cap of live runs (e.g. iOS 4, API 4, backend-b 3, backend-c 2).

Each refusal prints a `not picked up [reason]` line and pings once per distinct reason.

### 7.3 Duplicate guards

- One loop, enforced by `flock` on a lock file.
- **Claim first:** a ledger record keyed by Linear's internal id is written atomically
  (`os.replace`) before any tab exists.
- **Adopt, don't double:** an existing tab, run folder or open PR for the ticket is recorded as
  `manual` and left alone.
- Every pass re-reads the ledger and the multiplexer's live agent list, so a restart is safe.
- A finished record never runs again without `retry`.

### 7.4 Lifecycle

```
claimed → dispatched → running ⇄ blocked → delivered → cleaning → cleaned
                    ↘ lost (agent gone before a PR)   ↘ closed (PR closed unmerged)
          failed (dispatch error / cleanup didn't finish)
```

- **Dispatch:**
  1. Create a tab with an explicit `--cwd` (the repo's main checkout) and label
     `<T> · <4 title words>`.
  2. **Verify the pane's cwd.**
  3. Start the agent with pinned model and effort args.
  4. **Verify the agent's cwd.**
  5. Send the kickoff (`/build-x {ticket}{mc_flag} --unattended`) plus the title clause and the
     tab ids.
  6. Move the Linear ticket to its team's first "started" status. This is the only automatic
     Linear write.
- **Watch:** read the agent's status and the child's `state.yaml`.
  - `blocked` → one ping per episode.
  - `waiting: owner` → one ping with the reason.
  - No run state after a grace period → one ping.
  - An idle screen ending on an API error → resume once after 2 minutes, then ping.
  - Logged out → pause that host's runs and ping. The other host carries on.
  - A start blocked by a CLI "update available" prompt → launch with update checks off, retry
    twice, then ping with the screen line.
- **Delivered:** the state's done key is set and `pr` is set → ping with the PR.
- **Cleanup:** PR merged (or ticket completed) and the agent idle → prompt the repo's cleanup
  command → the run folder moves to `task/_archive/<T>` → close the tab.

Pings go to a macOS notification plus a multiplexer notification. Every transition is appended
to `events.log`.

### 7.5 Coordinators (questions without the owner)

For each hub task with active runs:
1. OPEN clarify questions not yet sent → wake (or start) a tab `mc · <slug>` running
   `/mc clarify <slug> --autopilot`. It answers with sources or marks `NEEDS-OWNER`.
2. `NEEDS-OWNER` → one ping per question. The owner answers in that tab.
3. A waiting run whose blocking questions are all ANSWERED → the loop prompts the run's own agent
   with its resume command, and the harness re-reads the file.
4. No active runs left → close the coordinator tab the loop opened.

The owner can make their own hub session the coordinator by renaming its agent `mc-<slug>`.

### 7.6 Auto-merge chains (flag-gated features, end to end)

The rules live in the hub (`tasks/<slug>/autopilot.toml`), **never in Linear**, because
teammates can edit descriptions and the merge decision must not depend on them.

```toml
merge = "auto"
flag = "new-feature"                    # default-off local flag
repo = "ios-app"
allow_paths = ["App/Modules/NewFeature/**"]
[[ticket]]
spec = "F1-foundation"                  # tickets/F1-foundation.md; its ## Touches adds files
id = "T-1001"
```

1. Strict order: a ticket starts only after the previous PR merged.
2. No per-PR ping.
3. **Merge rules,** all required:
   - the handoff's Needs-you has no `[risk]`, `[product]` or `[approval]` item (`[device]` items
     go to the report)
   - every changed path is in `allow_paths` or the ticket's `## Touches`
   - no conflict, and the required check is green

   Then `gh pr ready` + `gh pr merge --squash --auto`.
4. **One rebase on conflict:**
   1. Disable auto-merge.
   2. Ask the run to rebase.
   3. Wait for the new head.
   4. Re-run every rule (a rebase can widen the diff).
   5. Re-enable auto-merge.

   A second conflict or a stall stops the chain.
5. Any miss records `merge_refused`, pings once, and **stops the chain**.
6. At the end the loop writes **one report**: per ticket the PR, merge state, Needs-you, decisions
   made, and every device step and "how to try it". The owner tests once.

### 7.7 Claude or Codex per run

Order of precedence: the ticket's `ai:` line → the repo's `default_ai` → the global
`default_ai`. A run keeps its host to the end (resume and cleanup). `handover <T>` moves a
stopped run to the other host. Skill commands are written `/x` and rewritten to `$x` for Codex.
This exists because the owner hits weekly Claude limits.

### 7.8 Files and operations

```
autopilot/mc-autopilot.py   run [--once] [--dry-run] | status | check | reset <T> | handover <T>
autopilot/config.toml       interval, workspace, default_ai, [ai.*] launch args, [repos.*] routing,
                            caps, kickoff/resume/cleanup commands, done values, merge_check
autopilot/selftest.py       ~100 checks of loop logic on fakes (no Linear, tabs or gh)
autopilot/state/            ledger.json · events.log · autopilot.lock · PAUSE   (git-ignored)
```

- Pause pickups: `touch state/PAUSE`. Park one ticket: `agent: hold`.
- Code changes load only on a loop restart. Run the selftest first.
- The Linear API key lives in the Keychain, prompted at setup and never echoed.
- Setup check sequence: `check` → `run --once --dry-run` (reads only) → `run`.

Example `[repos.*]` block:

```toml
[repos.api-repo]
path = "~/projects/api-repo"
cap = 4
teams = ["Mobile API"]
prefixes = ["API"]
kickoff = "/build-api {ticket}{mc_flag} --unattended"
resume  = "/build-api {ticket}"
cleanup = "/build-api-cleanup {ticket}"
done_values = ["DONE"]
```

---

## 8. Safety contract

### 8.1 Behavioral rules (`conventions.md`, abridged)

1. **Pull before investigating a sibling repo:**
   `git pull --ff-only --no-rebase --no-autostash origin <base>`. Never stash, reset, rebase or
   discard. If the pull is unsafe, stop and report. Never silently read a stale checkout.
   Record the sha.
2. **Worktree before modify.** The first edit happens only after a script created
   `.worktrees/<slug>/<repo>/`.
3. **Resume from disk.** Conversation memory is never the source of truth.
4. **Journal discipline.** Dated entries. The findings file is self-contained, with citations.
5. **Hub git:** commit each harness change, explicit staging, never force-push.
6. **Target repo git:** commits only in worktrees. Branch and PR conventions come from the
   registry. No tool attribution.
7. **No secrets, tokens, mnemonics or raw log dumps** in any committed file or PR. Quote minimal
   snippets.
8. **Gates:** meaty changes get a plan + owner gate. UI changes pause for the owner's device test
   before push (except auto-merge chains). Cleanup is confirm-gated once, then runs end to end.
9. **Ticket implementation goes to the repo's harness,** not the hub.
10. **Context budget:** read repo guides when work lands there; `CLAUDE.md` ≤60 lines.
11. **External artifacts** (tickets, chat posts, PR comments) each need their **own standalone
    yes**, never bundled into another approval, and **never created from a test or dry run**.
    Named exceptions: the draft PR of an approved run, the autopilot's status move, and a chain's
    merges.
12. **Decision questions are self-contained:** context, recommendation, one concrete question.
    Never "open this file to understand".
13. **Chat is the interface; files are the record.** Every reply says what changed files now
    contain and ends with numbered next steps.

### 8.2 Data hygiene

- Secret files (`.dev.vars`, `.env`) are on the Claude deny-list. Scripts that need them copy
  or source them internally and never print values.
- Upstream probes use dev keys inside a script. Output is redacted.
- Prod analytics are read-only, through Grafana/ClickHouse connectors.
- Slack is **pull-only** for runs: read the threads the owner shares, never keyword-search.
  The one exception is the knowledge intake (§9.3), which labels every claim.

### 8.3 Harness backups (because the harnesses are git-excluded)

- One backup script per harness copies its files into `backups/<harness>/<date>/` in the hub,
  committed and pushed to a private remote. Run manually, with no scheduler.
- **Hash-skip:** no new snapshot when nothing changed. `MANIFEST.sha256` per snapshot, checked on
  restore.
- **Tripwire:** the snapshot is refused if any path looks like a secret file (`*.env*`, `*.pem`,
  `*.key`, `*.p12`, `*.log`) or any content looks like a value (PEM blocks, cloud keys, webhook
  URLs, a secret-named variable with a long real value). Key *names* in docs do not trip it.
- The repo's `.git/info/exclude` is backed up too. Without it, the next session commits the
  harness into the team repo.
- Restore is dry-run by default and needs a typed confirm in the owner's own terminal.
- **Harness edits from the hub** happen only when the owner directs them, bracketed by pre and
  post snapshots (both committed) as the revert path, and logged in that harness's own CHANGELOG.

---

## 9. Learning loops (how the system gets better)

### 9.1 Build harness self-improvement

- **Version stamp per run:** protocol number + a hash over executable behavior only. Runs are
  compared only within a version.
- **Scorecard per run:** kickoff→PR hours, active hours, tokens and cost per agent, builds,
  review rounds, proven vs unverified items, Needs-you count, which learned checks fired.
- **Grade:** D = the owner opened a fix round or made 2+ code corrections · C = one fix round, a
  change request or a plan defect · B = one code correction · A = clean.
- **Retro every ~5 runs,** autonomous:
  - Start from escapes and name the layer that missed each one.
  - **Fix ladder:** code (script, hook, lint, selftest) → a review check (replay-gated: it must
    fire on the escape and not misfire elsewhere) → prose, only after two runs with a named
    signal. A prose rule whose escape recurs is replaced, not reworded.
  - Each candidate is APPLY, WATCH (expires after two batches) or DISCARD.
  - **No net growth:** instruction bytes are measured before and after. Removed text moves to
    `notes/` verbatim.
  - Checks with 0 fires in 90 runs retire, at most 3 per week.
  - It escalates to the owner only for safety, product policy or external authority.
- **Effect windows:** a watched change that did not move its metric is auto-reverted (API
  harness).

### 9.2 Hub retro

- Due when 5 tickets with build data closed since the last retro. It runs first on the next
  `/mc`, in a subagent.
- **Misses it hunts:**
  - a product, backend or design question that reached the owner during build
  - a hub answer the owner **reversed** (the worst miss)
  - a contract fix
  - a `[product]` item in a run's Needs-you
  - repeated cold-read causes
  - a lens gap
  - a `review-gap` found after the doc left the hub
- **Fix ladder:**
  1. a rule in `mc-spec-check.py`, a cold-reader line, a critic checklist line, or a template
     field
  2. a lesson row in `mc-lessons.md`
  3. prose (only on the second retro)
- **Limits:** one release per week, no net text growth except lesson rows, ≤30 lessons. Lessons
  unfired in 90 tickets retire.

Example lessons (generalized):
- A screen that moves money puts every payment and identity backend on the repo map.
- Every error a client must branch on has a machine-readable code.
- A value-moving tap is never a simulator proof.
- Expiry, retry and timeout states are product questions (refund? double pay?).
- Every displayed amount names its unit and source.
- Reusing a path at a new call volume means counting its sequential queries × latency first.
- A contract built on an unmerged PR pins its head sha and re-reads it at merge.
- When a decision changes a shape, mark the old findings section superseded in the same edit.

### 9.3 Second brain (`knowledge/`)

- An Obsidian vault of **maps, not territory:**
  - `systems/` (one page per repo or service)
  - `features/` (screens ↔ routes ↔ repos ↔ upstreams)
  - `decisions/` (cross-feature, with `valid_to`/`superseded_by`)
  - `glossary.md`, `index.md`
- **Page header:** `type`, `verified: <date>`, `sources: [<repo>:<path>@<sha>]`, provenance.
  `mc-knowledge-check.py` marks a page STALE when its sources moved.
- **Stays out:** payload fields, line numbers as truth, flag and config values, statuses, dates,
  secrets, individuals' names. A page says where the live truth is instead.
- **Brain first, live second:** every job reads the relevant pages, then verifies live. When a
  task closes, the brain-keeper agent drafts or updates pages; the human reviews and commits.
- **Intake** (`/mc intake`, weekdays):
  1. A cheap-model triage reads the day's chat channels.
  2. Extractors pull candidate facts from merged PRs, tracker docs, notes and meeting notes, each
     labeled DECIDED / PROPOSED / DISCUSSION / UNCLEAR, with its hedge words and link.
  3. The brain-keeper tries to prove DECIDED items against code.
  4. Nothing reaches the brain without proof or the owner's yes at the weekly `/mc intake review`.
- A small **golden-set eval** (`mc-brain-eval.py`) checks that the brain answers known questions
  correctly.

### 9.4 Scoreboard

`mc-scoreboard.py` aggregates every harness's scorecards and the hub's score sheet:
- escapes (runs where the owner caught a bug)
- owner touches
- cost
- harness size
- review-check fires
- autopilot outcomes
- clean tickets
- auto-answered questions

A skill renders it as a dashboard. Use it to decide what to fix next. Outcome metrics grade;
diagnostic metrics explain.

---

## 10. Adopting this: a suggested order

Do not build it all at once. This setup grew over about four months, and each piece answered a
measured pain.

1. **Hub skeleton (day 1):** a tiny `CLAUDE.md`, a `config.md` registry,
   `additionalDirectories`, `tasks/<slug>/` with `inputs/state/journal/findings`, a
   `/mc`-style router with investigate + answer sizes, `pull --ff-only` before reading, and a
   worktree script for changes.
2. **One build harness** for your busiest repo:
   - run folder + worktree + draft PR + independent reviewer + handoff with `Needs you`
   - a quick lane and a full lane
   - every gate a script that exits non-zero
   - git-exclude it and back it up into the hub with a secret tripwire
3. **Spec link:** ticket contract template + `INDEX.md`/`DECISIONS.md` + `--mc <slug>` +
   the clarify file + `/mc clarify` with a cited-sources-only lookup agent.
4. **Scorecard + retro** in the build harness. Grade on owner touches and escapes. Fix ladder
   code-first. No net growth.
5. **Spec pipeline:** parallel repo readers and Figma catalogers, one ASK batch, the cold reader,
   then the spec checker.
6. **Autopilot Phase 1:** a notes-block flag, the eligibility checks, claim-first ledger, one
   tab per run with cwd verification, `waiting:` pings, cleanup after merge. Start with
   `--dry-run`.
7. **Autopilot Phase 2:** `--unattended` + coordinators.
8. **Break-it review + lenses** once contracts start crossing team boundaries.
9. **Second brain + intake** once you have enough closed tasks to feed it.
10. **Auto-merge chains** last, and only for flag-gated, mock-backed work with path allowlists.

### Principles to keep

- **Disk is memory;** conversations are disposable.
- **Pointers, not restatements** in kickoffs. Every restated spec drifts.
- **Code over prose** for any rule that matters. Prose rules that break twice get replaced.
- **One channel for the human** (`Needs you`). Everything else is a statement.
- **Gate only real decisions.** "Confirm my recommendation" wastes the human's time.
- **The author never reviews itself.** Reviewers start cold.
- **"Not verified" is honest.** Never relabel a missing proof.
- **"0 tests ran" is a failure.** "Unchanged" needs a baseline you actually ran.
- **External writes need their own yes.** Never from a test run.
- **Pin subagent models;** let the human pick the main model.
- **Budget context:** progressive disclosure through references and on-demand guides.

---

*Generalized from a live setup as of late 2026. Tool names (Claude Code, Codex, Herdr,
Linear, GitHub, Figma, Obsidian) are real. Repo names, hosts, orgs and people are placeholders.*

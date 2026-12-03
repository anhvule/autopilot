# Roadmap: deferred capabilities after Tower

Source: grilling session (2026-12-02) against [agent-harness-blueprint.md](../../agent-harness-blueprint.md), [api-harness-deep-dive.md](../../api-harness-deep-dive.md), [ios-harness-deep-dive.md](../../ios-harness-deep-dive.md), and current `main` (`0306c93`). Vocabulary: [CONTEXT.md](../../CONTEXT.md). Prior plan: [2026-11-autopilot-and-tower.md](2026-11-autopilot-and-tower.md).

This is a **roadmap** only: ordered capabilities, exit criteria, and non-goals. It is not an implementation plan. The next `/writing-plans` cycle should cover **capability 1 only** (then stop), unless the owner re-opens scope.

House rules stay: a rule that matters is a checker that exits non-zero; every change ends with `python3 selftest.py` passing. Architecture stays [ADR 0001](../adr/0001-shared-core-plus-generated-stack-adapter.md) (shared core + stack adapter) and [ADR 0002](../adr/0002-goal-first-runs-over-staged-pipeline.md) (goal-first; no staged routers).

## Settled decisions

| # | Decision |
|---|---|
| Q1 | Pain-first: close deferred capabilities when they unblock real runs; not for blueprint parity alone. |
| Q2 | Deliverable for this work: one roadmap under `docs/plans/`; implementation plans come later, one capability at a time. |
| Q3 | Keep ADR 0001/0002: deepen adapters and checkers under goal-first; do not revive staged `build-ios` / `build-api` routers. |
| Q4 | Pain surface today: iOS and API roughly equal. |
| Q5 | Candidate set: API stack adapter and iOS adapter depth IN; docs honesty IN; slot pool, auto-merge chains, Codex, second brain OUT; staged pipelines OUT; hub-level retro WATCH. |
| Q6 | Roadmap success bar: ordered capabilities + measurable done-when + explicit non-goals; no week schedule; no task breakdowns here. |
| Q7 | Hub specs stay in-house for now: break-it is on the roadmap **after** both adapters, not in parallel with them. |
| Q8 | Order: docs honesty → API stack adapter → iOS adapter depth → break-it → stop. |
| Q9 | This file: `docs/plans/2026-12-deferred-capabilities-roadmap.md`. |
| Q10 | Each IN capability gets one measurable done-when and a clear out-of-slice list. |
| Q11–Q14 | Done-when text below. |
| Q15 | Write this roadmap; do not start implementation or a writing-plans doc until the owner asks. |

## Current state (facts)

| Capability | Status now |
|---|---|
| Autopilot + Tower | In-tree (`autopilot/`, `tower/`); README still wrongly groups Autopilot with “deferred” |
| API stack adapter | Absent — only `generic.py`; hub has `spec probe`, not a build adapter |
| iOS adapter | Partial — `ios.py` / mock / tx / design / media; no slot pool; fingerprint reuse not a first-class done gate |
| Auto-merge chains | Contract checks in `spec.py` only; no runtime chain; hooks stay draft-only |
| Break-it critics / lenses | Absent |
| Second brain / Codex / hub-level retro / Herdr | Absent or deferred (Tower plan § “Still out of scope”) |

## Order of work

### 0. Docs honesty

**Done when:** `README.md` and `docs/REPO_OVERVIEW.md` §11 no longer list **Autopilot** as deferred. The deferred list matches reality: auto-merge **chains**, break-it critics and lenses, second brain, Codex adapters, simulator slot pool, hub-level retro (and any item this roadmap still parks). Point readers at Autopilot/Tower as present, with config/`autopilot check` caveats as today.

**Out of this slice:** rewriting deep-dive docs; new ADRs.

### 1. API stack adapter (first real build)

Under ADR 0001 this is an **`adapter = "api"`** stack adapter for the goal-first `/harness:build` path — not a port of staged `build-api`.

**Done when** selftests prove:

1. Per-run **dev server** on a ledger-assigned port (no shared default port across parallel runs).
2. Secrets copied or sourced by script only; the model never reads the secrets file.
3. `prove` / `checks` can hit localhost with auth redacted in logs/evidence.
4. **OpenAPI contract-diff** against base (or a spec generated from base) fails the run on undeclared breaking changes.

**Out of this slice:** e2e `coverage-map` + wip promotion via retro; full SessionEnd multi-server GC beyond stopping this run’s server; staged planner/worker units; SendMessage continuation units from the API deep dive.

**Next step after this roadmap is approved:** one implementation plan for **capability 1 only**.

### 2. iOS adapter depth

Slot pool stays out (Q5). Deepen the existing iOS adapter.

**Done when** selftests/checkers prove:

1. Content-addressed **build fingerprint** reuse (a commit after a build can keep its proof; HEAD alone is not the fingerprint).
2. **0 tests executed = failure** on the adapter path is airtight.
3. Existing design / media / tx gates remain; no warm `.worktrees/slot-NN` pool.

**Out of this slice:** simulator slot pool; MobileBuildMCP install/ops beyond what `references/ios.md` already requires; OTA/perf skills from the iOS deep dive; staged PLAN→BATCH router.

### 3. Break-it (hub), later

After capabilities 1–2. Specs are still in-house (Q7); this is preparation for the day contracts leave the hub.

**Done when:**

1. Hub can run **one** break-it pass on a contract (owner + partner stances, or one strongest-model critic with two stances).
2. Every finding gets a disposition.
3. `spec-check` (or a sibling checker) refuses READY while any finding is undecided.

**Out of this slice:** security/privacy/analytics **lenses** (follow-on); second brain; review-kit paste packs beyond what the checker needs; forcing break-it on every task kind.

## Explicit non-goals (this roadmap)

- Staged `build-ios` / `build-api` pipelines (ADR 0002).
- Simulator **slot pool**.
- Auto-merge **chains** (keep Tower-plan park; contract fields may remain).
- Codex adapters (config `[ai.*]` slot may stay reserved).
- Second brain (`knowledge/`, intake, brain-eval).
- Hub-level retro (repo `/harness:retro` remains; no hub aggregate loop yet).
- Herdr terminal backend (tmux remains first).
- Blueprint “adoption order” items 9–10 as a commitment in this file.

## Relationship to other docs

| Doc | Role after this roadmap |
|---|---|
| [2026-11-autopilot-and-tower.md](2026-11-autopilot-and-tower.md) | Autopilot/Tower milestones; its “still out of scope” list still holds except where this roadmap **schedules** break-it later |
| Blueprint §10 | Historical adoption order; this roadmap is pain-first and may reorder |
| API / iOS deep dives | Source designs for adapter hooks; not specs to reimplement verbatim |
| README deferred blurb | Fixed in capability 0 |

## Stop condition

When capabilities 0–3 meet their done-when lines (or the owner drops one in writing), this roadmap is complete. Further deferred capabilities need a new grilling + roadmap — do not silently extend this file into an unbounded backlog.

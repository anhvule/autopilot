# Plan: closing the gaps found on 2026-12-03

Source: grilling session (2026-12-03) against the [gap analysis](../2026-12-gap-analysis.md), checked at `main` @ `343ae50`. Vocabulary: [CONTEXT.md](../../CONTEXT.md). Follows the [deferred-capabilities roadmap](2026-12-deferred-capabilities-roadmap.md); it does not extend that file.

House rules stay: a rule that matters is a checker that exits non-zero, and every ticket ends with `python3 selftest.py` passing. Architecture stays [ADR 0001](../adr/0001-shared-core-plus-generated-stack-adapter.md) and [ADR 0002](../adr/0002-goal-first-runs-over-staged-pipeline.md). New: [ADR 0004](../adr/0004-hooks-fail-closed-on-old-python.md) and [ADR 0005](../adr/0005-proofs-bound-to-build-fingerprint.md).

Tickets live in [`.scratch/gap-closure/issues/`](../../.scratch/gap-closure/issues/). Each is one run and one PR. The spec for all nine is [`.scratch/gap-closure/spec.md`](../../.scratch/gap-closure/spec.md).

## Where the roadmap stands

| Capability | State |
|---|---|
| 0. Docs honesty | Done |
| 1. API stack adapter | **Not done.** Done-when 4 fails: the contract diff never stops a run (gap analysis D2). Closed by tickets 03 and 04 |
| 2. iOS adapter depth | Open. Tickets 05 and 06 |
| 3. Break-it | Open. Ticket 09 |

## Settled decisions

| # | Decision |
|---|---|
| Q1 | Scope: gap analysis §8 items 1–5 and 7. Coordinators (item 6) go on the watch list |
| Q2 | This plan plus numbered tickets under `.scratch/gap-closure/`. The plan's own PR lands the roadmap, the gap analysis and this plan on `main`. The untracked tickets 06–08 under `.scratch/deferred-capabilities/` are replaced by tickets here |
| Q3 | D1: hooks run through a launcher that finds Python 3.11+; with none found, or on any failure to start, the guard exits 2 (ADR 0004) |
| Q4 | D2: a breaking change passes only as a **declared break**, listed under `## Breaking changes` in the ticket contract |
| Q5 | D2: extend the in-house differ (fields, types, required inputs, enum values; same-file `$ref`; JSON only). No `oasdiff` |
| Q6 | `agent: retry`: no pain seen, so watch list |
| Q7 | Proofs are bound to a **build fingerprint**: a content hash of the built tree in the core, plus an optional `fingerprint_extra` adapter hook. No path ignore list (ADR 0005) |
| Q8 | iOS: an unknown test count fails, the same as zero. Default patterns cover XCTest and Swift Testing |
| Q9 | Tx arming is one-shot: one arming lets one value-moving tap through. The 15-minute limit stays as a ceiling |
| Q10 | During an iOS run the guard always refuses shell tap tools (`axe`, `idb ui`, `cliclick`, `osascript` clicks), armed or not |
| Q11 | I6 becomes a done gate (test count at HEAD ≥ base, unless the contract declares the drop). I6 and I7 are written into the build skill. No skip-marker scan |
| Q12 | Break-it: one critic agent run twice (owner stance, partner stance), findings in `<task>/break-it.md`, dispositions fixed / asked / rejected with reason / handed |
| Q13 | Ticket order as below |
| Q14 | ADRs for Q3 and Q7 only |

## Tickets

| # | Ticket | Blocked by |
|---|---|---|
| 01 | [Green suite on macOS: dead-group kill, free test port](../../.scratch/gap-closure/issues/01-green-suite-macos.md) | — |
| 02 | [Hooks find Python 3.11+ and fail closed](../../.scratch/gap-closure/issues/02-hooks-python-launcher-fail-closed.md) | 01 |
| 03 | [Contract diff sees fields, types and enums](../../.scratch/gap-closure/issues/03-api-contract-diff-schema-depth.md) | 01 |
| 04 | [Contract diff gates done; declared breaks](../../.scratch/gap-closure/issues/04-api-contract-done-gate.md) | 03 |
| 05 | [Proofs bound to a build fingerprint](../../.scratch/gap-closure/issues/05-core-build-fingerprint.md) | 01 |
| 06 | [iOS: zero or unknown tests fail](../../.scratch/gap-closure/issues/06-ios-zero-or-unknown-tests-fail.md) | 01 |
| 07 | [One-shot tx arming; shell taps refused](../../.scratch/gap-closure/issues/07-ios-one-shot-arming-shell-taps.md) | 02 (same guard) |
| 08 | [Tests never weakened (I6), never fabricated (I7)](../../.scratch/gap-closure/issues/08-i6-test-count-gate.md) | 04 (reuses its declared-in-contract check) |
| 09 | [Hub break-it pass with dispositions](../../.scratch/gap-closure/issues/09-hub-break-it-dispositions.md) | 04, 06 (roadmap order, not code) |

Ticket 01 goes first because every ticket's done bar is `python3 selftest.py`, which fails on macOS until it lands. Ticket 02 follows: until then, the safety hooks may be off on any machine whose `python3` is older than 3.11. After 01, tickets 02, 03, 05 and 06 can run in parallel.

Landing the planning docs (the roadmap, the gap analysis, this plan, the spec, ADRs 0004–0005, the glossary terms and the tickets) is the `plan/gap-closure` branch's own PR, not a ticket. After it merges, delete the untracked tickets 06–08 under `.scratch/deferred-capabilities/issues/` in the main checkout; tickets 05, 06 and 09 here replace them.

## Watch list

Not in this plan. Each needs a real run it would have unblocked before it is planned.

- Coordinators: wake the hub for a waiting run's question and resume the run (BP §7.5)
- `agent: retry` and unblock states other than `completed` (BP §7.1–7.2)
- Lenses: security, privacy, analytics (BP §4.6)
- Everything the roadmap already lists as a non-goal

All other Deferred or Missing rows in the gap analysis are blueprint parity and stay out under roadmap rule Q1.

## Stop condition

The plan is complete when tickets 01–09 are merged (or the owner drops one in writing) and the roadmap's capabilities 1–3 meet their done-when. Anything further needs a new grilling.

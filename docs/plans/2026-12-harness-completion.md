# Plan: completing the harness

Source: grilling session (2026-12-04) against the [gap analysis](../2026-12-04-gap-analysis.md), checked at `main` @ `41cec9a`; this plan is written at `main` @ `77c96e1`. Vocabulary: [CONTEXT.md](../../CONTEXT.md). It follows the [gap-closure plan](2026-12-gap-closure.md), whose stop condition asked for a new grilling, and the [deferred-capabilities roadmap](2026-12-deferred-capabilities-roadmap.md). It extends neither.

House rules stay: a rule that matters is a checker that exits non-zero, and every ticket ends with `python3 selftest.py` passing. Architecture stays [ADR 0001](../adr/0001-shared-core-plus-generated-stack-adapter.md) through [ADR 0005](../adr/0005-proofs-bound-to-build-fingerprint.md). No new ADR in this plan; milestones that need one write it when they start.

Tickets for M0–M2 live in [`.scratch/harness-completion/issues/`](../../.scratch/harness-completion/issues/). Each is one run and one PR. Their spec is [`.scratch/harness-completion/spec.md`](../../.scratch/harness-completion/spec.md).

## Settled decisions

| # | Decision |
|---|---|
| Q1 | Scope is every open gap in the analysis (§4) **and** every parked item (§5). The pain-first rule of roadmap Q1 no longer decides *whether* an item is built |
| Q2 | Safety gaps are built first and proactively; a first **live run** comes before the Autopilot gaps |
| Q3 | Same shape as gap-closure: this plan, one spec, numbered tickets under `.scratch/`, landed by the `plan/` branch's own PR |
| Q5 | G1 and the gap analysis §7 housekeeping are one ticket (01) |
| Q6 | M0–M2 run in manual sessions. Autopilot takes later tickets once M2 proves it, except tickets that change Autopilot itself |
| Q7 | §6 ("replaced by design") stays out: staged pipelines, hand-built harnesses and Herdr remain replaced by ADRs 0001, 0002 and tmux |
| Q8 | The live run reshapes and reorders later milestones; it does not drop items |
| Q9 | Milestones. Full tickets only for M0–M2; every later milestone starts with a short grilling against the live-run findings, then gets its tickets |
| Q10 | Name: `harness-completion` |
| Q11, Q17 | Milestone order as below |
| Q12 | G1: `hub new` validates everything before creating the task folder, and refuses `--ask-file` with trailing words on every Python version |
| Q13 | S1: one secret list. Settings deny rules for every tool that takes one are generated from it; the guard covers what rules cannot; the rest is a stated limit. A sandbox-level block is a follow-up idea |
| Q14 | S6: snapshots go to dated folders in the hub, committed and pushed, taken by hand. `retro` takes one before and one after it applies changes |
| Q15 | I1: a required, per-machine **simulator pin** (device and runtime) in a git-ignored file, overridable by environment. The runtime joins the build fingerprint. Contracts still may not name devices |
| Q16 | I7 + C7: the run declares its **risk areas**; each needs a tagged item with a non-static proof (`transactions` needs `tx`). A risk item can be `not verified` only with an owner **waiver** under `## Waivers`, reported as WAIVED. Runs carry 2–6 acceptance items |
| Q18 | S2: keep branch upload; `media` accepts only captures taken with a UI snapshot and refuses **secret screens**. OCR and GitHub user-attachment upload are follow-up ideas |
| Q19 | S5: every failed check records a **failure class**; each class has a **retry cap**. Classes: `BUILD_FAIL`, `TEST_FAIL`, `RUNTIME_BROKEN` (cap 2), `LINT` (no cap), `ENV_FLAKY` (one free retry), `ENV_BLOCKED` (stop that step), `UNVERIFIABLE` (becomes `not verified`). Resized S → M |
| Q20 | S4: hit-test taps against the latest snapshot; refuse Confirm/Approve unless armed; refuse `eval` and variable-held commands during an iOS run |
| Q21 | S3: seeds and OTPs are typed by `harness ios type`, which never prints the value; the guard lets exactly that command through |
| Q22 | ADRs are written when their milestone starts. M0–M2 need none |
| Q23 | Ticket list as below (the S1, S4 and S3 rows each split in two at ticket breakdown) |
| Q24, Q28 | The live run uses one API repo and one iOS repo, 2–3 scratch tickets each, picked up by Autopilot from Linear, Tower in shadow. The owner names the repos when M2 starts |
| Q25 | The plan's sequential groups are **milestones**; "wave" keeps its glossary meaning |
| Q26 | New glossary terms: failure class, retry cap, risk area, waiver, simulator pin, secret screen, live run, milestone |
| Q27 | Stop condition below |

## Milestones

| M | Items | Done when |
|---|---|---|
| 0 | G1, §7 housekeeping | `python3 selftest.py` passes on macOS with Python 3.12, and every gap-closure ticket's status matches its PR |
| 1 | Safety: S1, S6, I1, I7 + C7, S5, S2, S4, S3 | Tickets 02–12 merged; each gap's row in the analysis can be marked closed |
| 2 | First live run | `live-run-findings.md` exists and every failure in it maps to a ticket row. iOS half: JAC-6 on Spendly; its findings are planned in [jac-6-gap-closure](2026-12-jac-6-gap-closure.md) |
| 3 | Unattended: A2, A4, A5, A3, A6, A7, C8, then A1 | Selftests prove: `agent: retry` re-runs a finished ticket only when its description changed; on-screen API error, logged-out agent and update prompt each recover or ping as BP §7.4 says; a completed ticket and a PR closed unmerged both reach a terminal status; unblock states are configurable; the dispatch kickoff carries the session title; "mark agent ready" runs `spec-check` first; a run-status command covers any run; a waiting run resumes once all its blocking questions are answered |
| 4 | Review integrity: H2, L4, C4, C9, lenses (§5) | Break-it has claim tables, a document snapshot that reopens on edit, a review kit and `review-gap` events; the retro replay gate verifies fires and misfires from replay output; a new regression test must be shown failing without the fix; skill amendments exist; security, privacy and analytics lenses run on their triggers and a checker refuses undecided lens rows |
| 5 | Core-run parity: C1, C2, C3, C5, C6, C10 | Standard lane and the meaningful-change rule; the entry flags; fix-mode rebase and scope gate; `harness pr` self-assigns and checks title length and migration numbers; the full verify index; the check ladder's tiers, known-red age, path rules and Docker serialization |
| 6 | API adapter: P1, P2, P3 | `wip/` e2e promotion; probe response schemas taken from the spec with fuller JSON Schema; the contract diff reads YAML, follows cross-file `$ref` and can boot the base branch to dump its spec |
| 7 | iOS adapter: I2, I3, I6, I9, I10, I5, I4, I8, then the slot pool (§5) | Each item meets its row in iOS §7.3–§7.9, §3, §4, §6, §8 and §11 as decided in the M7 grilling |
| 8 | Hub and learning: H1, L1, L2, L3, L5, hub retro and lessons table (§5) | `design` and `change` task kinds with hub-made worktrees; cost and phase timing; full scorecard budgets; the weekly release cap and a scripted watch revert; a cross-harness scoreboard; a hub retro with a lessons table |
| 9 | Auto-merge chains (§5) | A chain merges only under BP §7.6's three rules, with one rebase, then stops and reports. Needs an ADR that lifts the draft-only stop for chains only |
| 10 | Codex adapters, per-run host, `handover` (§5) | A run can start on either host by precedence, keeps it to the end, and can be handed over. Needs an ADR for a second host |
| 11 | Second brain, intake, golden-set eval (§5) | As BP §9.3, decided in the M11 grilling. Needs H1 and the hub retro first |

M3 runs after M2. M4–M8 touch separate parts and may run in parallel once M3 is done; their grillings decide the waves inside each. Auto-merge comes late because it removes the draft-only stop, the harness's last human gate.

## Tickets (M0–M2)

| # | Ticket | Gap | Blocked by |
|---|---|---|---|
| 01 | [Green suite; honest ticket states](../../.scratch/harness-completion/issues/01-green-suite-honest-ticket-states.md) | G1, §7 | — |
| 02 | [One secret list drives settings deny](../../.scratch/harness-completion/issues/02-one-secret-list-settings-deny.md) | S1 | 01 |
| 03 | [Guard closes the remaining secret-read paths](../../.scratch/harness-completion/issues/03-guard-secret-read-paths.md) | S1 | 02 |
| 04 | [Hub-backed harness backups](../../.scratch/harness-completion/issues/04-hub-backed-backups.md) | S6 | 01 |
| 05 | [Per-machine simulator pin](../../.scratch/harness-completion/issues/05-simulator-pin.md) | I1 | 01 |
| 06 | [Risk areas and waivers](../../.scratch/harness-completion/issues/06-risk-areas-waivers.md) | I7, C7 | 01 |
| 07 | [Failure classes and retry caps](../../.scratch/harness-completion/issues/07-failure-classes-retry-caps.md) | S5 | 06 |
| 08 | [PR media refuses secret screens](../../.scratch/harness-completion/issues/08-media-secret-screens.md) | S2 | 01 |
| 09 | [Guard refuses `eval` and variable-held commands in iOS runs](../../.scratch/harness-completion/issues/09-guard-eval-variable-commands.md) | S4 | 03 (same guard code) |
| 10 | [Tap guard hit-tests covering elements](../../.scratch/harness-completion/issues/10-tap-guard-covering-elements.md) | S4 | 09 (same guard code) |
| 11 | [Seeds typed by script](../../.scratch/harness-completion/issues/11-seeds-typed-by-script.md) | S3 | 09 |
| 12 | [OTP typed by script](../../.scratch/harness-completion/issues/12-otp-typed-by-script.md) | S3 | 11 |
| 13 | [First live run](../../.scratch/harness-completion/issues/13-first-live-run.md) | M2 | 02–12 |

After 01, these chains can run in parallel: 02 → 03 → 09 → {10, 11 → 12}; 04; 05; 06 → 07; 08. Tickets 09 and 10 wait on the guard chain because they edit the same guard code, the rule gap-closure used.

## Follow-up ideas

Not scheduled. Each is a candidate row for the milestone grilling it fits.

- Block secret reads at the filesystem level with Claude Code's sandbox, so the guard is not the only barrier (from Q13).
- OCR the PR media image as a second secret-screen check (from Q18).
- Upload PR media as GitHub user attachments so nothing is committed (from Q18).
- Make the hub's `spec-check` require risk tags when a contract touches a deep area (from Q16).

## Manual steps

- After this plan merges, in the main checkout, delete the files under `.scratch/deferred-capabilities/issues/` that `main` does not track (01, 06, 07, 08). Gap-closure already replaced them.

## Stop condition

This file stays the master list for M0–M11. The plan is complete when every milestone is merged or the owner drops it in writing. New gaps found along the way are added as rows here, not as a new plan. The one exception is the findings from M2's iOS live run (JAC-6): there were 38, too many for rows here, so they are planned in [jac-6-gap-closure](2026-12-jac-6-gap-closure.md), and this file links to it from the M2 row.

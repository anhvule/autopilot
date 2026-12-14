# Roadmap: PR lifecycle gaps (stale base, risk, reproduction, docs, PR watch, run caps)

Source: grilling session (2026-12-08) that compared the harness with a public walkthrough of another agent-engineering workflow (a pipeline that takes a finished change to a clean PR, then watches the PR until merge). Checked against current `main` (`d54ead5`). Vocabulary: [CONTEXT.md](../../CONTEXT.md). Sibling roadmap: [2026-12-deferred-capabilities-roadmap.md](2026-12-deferred-capabilities-roadmap.md).

This is a **roadmap** only: ordered capabilities, exit criteria and non-goals. It is not an implementation plan, and no ticket files are written until the owner asks (as in the sibling roadmap's Q15).

House rules stay: a rule that matters is a checker that exits non-zero, and every change ends with `python3 selftest.py` passing. Architecture stays [ADR 0001](../adr/0001-shared-core-plus-generated-stack-adapter.md) and [ADR 0002](../adr/0002-goal-first-runs-over-staged-pipeline.md).

## Settled decisions

| # | Decision |
|---|---|
| Q1 | Scope: capabilities A–F below. Clickable clarify answers in Tower (an HTML or button view of clarify questions) is **parked**. |
| Q2 | Evidence bar: the four small gates (A–D) are built now as preventive work. PR watch (E) and run caps (F) are designed here but built only when their trigger fires. |
| Q3 | Deliverable: this one roadmap. Ticket files come later, one capability at a time. |
| Q4 | Written from a fresh worktree off `origin/main`. Any older checkout and its uncommitted edits are left alone. |
| Q5 | A separate track from the API/iOS roadmap. Its tickets may go in between adapter tickets, since they touch `pr`/`done`, not adapters. |
| Q6 | Stale base: stale only when the new base commits overlap files the run changed, or the merge is not clean. The run catches up by **merging** the base in, never by rebasing, so the force-push guard stays as it is. Checks, proofs and review of the delta run again. |
| Q7 | Review depth comes from a script (lane + `Risk areas:`), never from the run's judgment. |
| Q8 | `--fix` must attempt a red-then-green reproduction; `not-verified` with a reason is allowed and disclosed. |
| Q9 | Docs pass is an opt-in checker driven by `[docs] watch`, with a written waiver in the PR body. |
| Q10 | PR watch ships in two steps: notify-only first, then a bounded fix turn (2 tries, then blocked). |
| Q11 | PR watch trigger: a delivered PR sat red or conflicted for more than 24 h before the owner noticed. |
| Q12 | Run caps: a token cap and a wall-clock cap, whichever comes first. A capped run is blocked and the owner notified; it is never killed. Trigger: one run above 2× the median tokens per run. |
| Q13 | Merge conflicts: the run resolves conflicts in files it changed. A conflict in a file it did not change makes it `wait owner`. |
| Q14 | The CI fix turn is a new `--ci` mode. Its `ci-fix` event is on the scorecard but does not count toward the Grade. |
| Q15 | Order A → B → C → D, one ticket and one draft PR each. |
| Q16 | New terms are defined below and added to CONTEXT.md by the PR that builds each one. |

## Current state (facts, on `main` `d54ead5`)

| Capability | Status now |
|---|---|
| Risk in PR body | `intent.md` must have a `Risk areas:` line (`RISK_AREA_LINE`, `harness.py:70`; `listed_areas`, `:433`). `pr_body_problems` (`:2336`) still requires only `## What`, `## Proof`, `## Notes`. The lane is in state (`lane`, `lane_touches`). |
| Reproduction for `--fix` | `prove --reproduction` exists, but `diagnosis.check_reproduction_args` (`diagnosis.py:355`) refuses it outside an investigate run. The build skill's `--fix` step says "Reproduce it as a failing proof where you can." |
| Base freshness | The base is fetched once, at `init` (`harness.py:1032`). `done` (`:2566`) has no gate on how far `origin/<base>` has moved. `flaky_problems` already diffs from the merge base. |
| Docs pass | None. |
| PR watch | Autopilot's `watch_one` (`autopilot.py:387`) → `try_cleanup` (`:413`) waits only for `MERGED`. A red CI or a conflict on a delivered PR raises nothing. |
| Run caps | Autopilot caps concurrency (`global_cap`, per-repo `cap`), not spend. `learn.transcript_tokens` (`learn.py:375`) counts tokens, but only for the scorecard. Investigate runs already have a probe `token_budget`. |
| Force-push | `hooks/guard.py:196` allows only `--force-with-lease=<ref>:<oid>`, "after an owner-asked rebase". Q6 keeps it that way. |
| Grade | `learn.grade` (`learn.py:298`): one owner `fix` makes C, two make D. |

## New terms (go into CONTEXT.md with their capability)

**Stale base**: the base has moved since the run's `base_sha`, and the new commits touch files the run changed, or merging them is not clean. A base that only moved elsewhere is not stale.

**Review depth**: the reading the PR asks of the owner, set by a script: skim, read the risky files, or read the diff.

**PR watch**: Autopilot's watch over a delivered draft PR until merge, for red CI and conflicts.

**Run cap**: a token or wall-clock limit on one run. Reaching it blocks the run; it never kills it.

## Order of work

### A. Risk section and review depth

**Done when** selftests prove:

1. `pr_body_problems` refuses a body without `## Risk`.
2. `## Risk` must name the lane and every name on the `Risk areas:` line of `intent.md`.
3. `## Risk` must carry the Review depth the script computes, and `pr` refuses a different one:
   - quick lane, no risk areas → `Review depth: skim`
   - quick lane, any risk area → `Review depth: read the risky files`, listing those files
   - full lane (including escalated and investigate runs) → `Review depth: read the diff`
4. `harness risk <T>` (or a `pr --print-risk` flag) prints the section's required lines, so the run copies them instead of guessing.
5. `references/run-files.md` documents the section.

**Out of this slice:** risk scoring beyond lane and areas; changing how the lane is chosen; any change to the Forward-port body beyond the same rule.

### B. Reproduction for `--fix`

**Done when** selftests prove:

1. `harness owner <T> fix` records the PR head at that moment as `fix_from_sha` in state.
2. `prove --reproduction` is accepted on a run with an open owner `fix`, with "before" = `fix_from_sha` instead of the deployed ref. It reuses `carry_tests` so the older tree can run the new test.
3. A reproduction that passes on `fix_from_sha` is recorded `not-verified` ("the bug did not reproduce before the fix"), not `pass`.
4. `done` fails when an owner `fix` has no reproduction proof, unless it is `not-verified` with a note, and the handoff names it on one line.
5. The build skill's `--fix` step 2 says this instead of "where you can".

**Out of this slice:** routing `--fix` into the investigate route; a Diagnosis for `--fix`; reproducing on a deployed ref.

### C. Stale base

**Done when** selftests prove:

1. `done` fetches `origin/<base>` and fails with `stale base` when it is a Stale base, naming the overlapping files or the conflict.
2. A base that moved with no overlap passes, and `pr`/`done` require the PR's `## Notes` to say `Base moved <n> commits, no overlap`.
3. `harness sync <T>` merges `origin/<base>` into the run branch with a merge commit (no rebase, no force-push), then marks checks, proofs and the review as stale, so the usual gates make the run redo them. Review covers only the delta from the merge.
4. A merge conflict in a file the run changed is left for the run to resolve. A conflict in any other file aborts the merge and runs `harness wait <T> owner "base conflict in <files>"`.
5. The guard's force-push rule is unchanged.

**Out of this slice:** rebasing; checking freshness at `init` or mid-run; Forward-port branches (their base is handled by the Hotfix route).

### D. Docs pass

**Done when** selftests prove:

1. A repo config section `[docs] watch = { "<code glob>" = "<doc path>", … }` is read. With no section, nothing changes.
2. `done` fails when the diff from the merge base touches a watched glob and its doc did not change, unless `## Notes` has `Docs: none needed — <why>`.
3. `harness-init` offers the section (with suggestions from what `inspect` found, such as an OpenAPI file or a README section), and `doctor` validates the globs and doc paths.

**Out of this slice:** checking what a doc says; generating docs; a reviewer prompt for docs.

### E. PR watch (notify landed; `--ci` still on trigger)

**Trigger (notify):** lifted by the 2026-12-14 review-and-landing grilling — see [2026-12-review-and-landing-roadmap.md](2026-12-review-and-landing-roadmap.md) Q3. **Trigger (`--ci` step 2):** unchanged (a delivered PR sat red or conflicted for more than 24 h before the owner noticed).

**Step 1, notify. Done when** selftests prove:

1. For a delivered, unmerged PR, Autopilot reads CI status and whether the PR merges cleanly (`gh pr view --json statusCheckRollup,mergeable`) on each pass.
2. A red or conflicted PR moves the ticket to `blocked` with `CI red: <check>` or `conflicts with <base>`, and notifies once per state change (macOS and Tower).
3. Green again moves it back to `delivered`, and cleanup after merge works as before.

**Step 2, bounded fix turn. Done when** selftests prove:

1. Autopilot sends `/harness:build <T> --ci` to the run's terminal when it is idle.
2. `--ci` records a `ci-fix` event. `learn.grade` ignores it; the scorecard and retro count it.
3. The `--ci` route follows the usual rules: reproduce the CI failure on the machine where possible, fix, review the delta, prove again, `pr`, `done`. A conflict uses capability C's `sync`.
4. After 2 `--ci` turns on the same PR without green, the ticket stays `blocked` and Autopilot sends nothing more.
5. A fix that would change what the PR does goes to the clarify file as a blocking question.

**Out of this slice:** marking ready or merging (the owner's); answering review comments; watching PRs the harness did not deliver.

### F. Run caps (built when its trigger fires)

**Trigger:** one run whose scorecard shows more than 2× the median tokens per run in that repo.

**Done when** selftests prove:

1. Config `[caps] tokens` and `[caps] hours` per repo, with defaults computed from the scorecards (about 3× the median tokens; 4 h) and shown by `autopilot check`.
2. Autopilot counts a running run's tokens with `learn.transcript_tokens` on each pass and measures wall clock from dispatch.
3. At either cap it sends the run to `harness wait <T> owner "run cap: <which>"`, moves the ticket to `blocked`, and notifies. It never stops the terminal.
4. The owner raises the cap for that ticket (`autopilot extend <T> --tokens <n> | --hours <n>`) or adopts it.

**Out of this slice:** caps on attended runs the owner started by hand (adopted runs are counted, not capped); cost in money; per-step budgets.

## Explicit non-goals (this roadmap)

- Rebasing run branches, or loosening the force-push guard.
- Auto-merge, or marking PRs ready.
- Clickable clarify answers in Tower (parked, Q1).
- A reusable worktree pool.
- Overnight goal loops with no ticket.

## Relationship to other docs

| Doc | Role after this roadmap |
|---|---|
| [2026-12-deferred-capabilities-roadmap.md](2026-12-deferred-capabilities-roadmap.md) | Unchanged order (docs honesty → API → iOS → break-it). This track runs beside it. |
| [ADR 0006](../adr/0006-incident-investigation-inside-the-build-run.md) and the Incident docs | Capability B reuses the Reproduction machinery with a different "before" ref; it does not make `--fix` an Incident. |
| [2026-11-autopilot-and-tower.md](2026-11-autopilot-and-tower.md) | Capabilities E and F extend Autopilot's watch loop; Tower only carries their notices. |

## Stop condition

This roadmap is done when A–D are merged with their CONTEXT.md terms, and E and F are either merged after their triggers fired or still waiting with no trigger recorded. Next step: a ticket contract for capability A only, when the owner asks.

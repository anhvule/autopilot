# Plan: live proving

Source: grilling session (2026-12-29) against every ticket under `.scratch/` on `main` @ `3e9e217`. Vocabulary: [CONTEXT.md](../../CONTEXT.md). This plan finishes the [harness-completion](2026-12-harness-completion.md) plan's M2, whose ticket 13 is half done, and then tries live what merged after it.

House rules stay: a rule that matters is a checker that exits non-zero, and every ticket that changes the harness ends with `python3 selftest.py` passing. No new ADR: nothing here is hard to reverse.

Tickets live in [`.scratch/live-proving/issues/`](../../.scratch/live-proving/issues/). There is no separate spec: the section below is the problem statement.

## Where main stands

122 tickets in nine sets. All are `done` or `resolved` except these:

- **harness-completion 13, the first live run.** The iOS half ran as JAC-6 on Spendly. The API repo, Autopilot dispatching from Linear and Tower in shadow never ran.
- **review-quality 03, 04, 05, 07, 09 and gate-integrity 16.** Built, never scored. There is no `evals/scores.json`.

Four more things came out of the check:

- **Almost nothing merged after JAC-6 has run live.** That is the gate-integrity set (merged as #118 without a trial on a Mac), pr-lifecycle 03–12, incident-investigation 01–09, and the Autopilot outage work (#133, #134). Their selftests use fakes.
- **Tower's shadow week did not happen.** tower-m3-m4 05 was `resolved`, but on 2026-12-29 `~/.harness/` held only a `backups` folder: no Tower config, no `shadow.log`, no `cost.log`. This plan's PR opens that ticket again.
- **CI runs on Ubuntu only**, so nobody knew whether the suite passes on a Mac. It does (ticket 01, 2026-12-29). The uncommitted `otp_cmd` fix in the `fix-selftest-macos` worktree, which this plan first took for an open bug, was on `main` already through #78.
- **Neither target repo has a CI check**, and `cosmos-transit-backend` has no OpenAPI file.

## Settled decisions

| # | Decision |
|---|---|
| Q1 | Live proving leads. Fixes come from its findings. Code improvement comes last, apart from Q17 |
| Q2 | The owner's Mac (Xcode 27.3, Python 3.15) hosts the Live trials |
| Q3 | Spendly is the iOS repo again, so JAC-6 is the figure before. `cosmos-transit-backend` is the API repo |
| Q4 | The reviewer baseline, 42 runs, is in this plan and runs before any Live trial. The owner agreed to the runs |
| Q5 | Two Live trials. The first is ticket 13 as written. The second, after the first one's fixes, has one scenario for each newer capability |
| Q6 | Replaced by Q24. Was: tower-m3-m4 05 is opened again. Live trial 1 starts its shadow week |
| Q7 | No structural work without a finding that points to it. `adapters/api.py` and `harness.py` are not split here |
| Q8 | The dev checkout moves to `main`. Its `pyver` patch and old copies of tickets are put away in a stash. Only worktrees and branches that are clean and wholly in `main` are removed |
| Q9 | This plan, plus numbered tickets under `.scratch/live-proving/`, landed by its own PR. Ticket 13 keeps Live trial 1's checklist |
| Q10 | One of the API scratch tickets adds an OpenAPI spec for a few routes, so Live trial 2 can use contract-diff. Every PR in a target repo stays a draft |
| Q11 | The full suite runs on macOS from `main` before anything else, and again on the commit each Live trial runs from. CI stays on Ubuntu; no macOS job |
| Q12 | `feat/pr-lifecycle`, three older stashes and five other local branches hold commits that are not in `main`. They are left as they are (see Owner actions) |
| Q13 | Scratch tickets go in the Linear team JAC-6 came from. Keys are the owner's to enter; `autopilot check` passes and a dry run reads Linear before a trial starts |
| Q14 | Live trial 1: four tickets, two for each repo, attended, dispatched by Autopilot from Linear |
| Q15 | Replaced by Q24. Was: Tower stays in shadow through both trials. The cost review and live sends stay with tower-m3-m4 05, outside this plan |
| Q16 | Every failure, stall or manual rescue is a row in `live-run-findings.md`. P1 and P2 rows become tickets here and are fixed before the next trial. P3 rows are parked. Opus builds the tickets and Fable reviews them |
| Q17 | One improvement ticket now: the CI selftest under 8 minutes, down from about 11–15, with no test removed or weakened. It runs beside the baseline |
| Q18 | New glossary term: **Live trial** |
| Q19 | One Spendly ticket in Live trial 1 is a visible UI change, for the iOS design review #118 owes. The other is logic only |
| Q20 | Live trial 2 runs in `cosmos-transit-backend`. Its Incident is planted on a tagged commit unless trial 1 turns up a real one. Evidence is pasted unless the owner adds a key for Render's logs. The owner creates the release branch |
| Q21 | The baseline changes no prompt. Reviewer prompt work opens only when a Live trial finding is an Escape with layer `review` |
| Q22 | Stop condition as below. A third trial, Unattended runs and Tower's notices each need a new grilling |
| Q23 | Order as in the ticket table |
| Q24 | Added 2026-12-29: Roci is the owner channel and calls Autopilot; Tower does not run ([ADR 0008](../adr/0008-roci-is-the-owner-channel.md)). This replaces Q6 and Q15. The [roci-owner-channel](../../.scratch/roci-owner-channel/spec.md) tickets come before Live trial 1 |

## Tickets

| # | Ticket | Who | Blocked by |
|---|---|---|---|
| 01 | [The selftest is green on macOS](../../.scratch/live-proving/issues/01-selftest-green-on-macos.md) | agent | — |
| 02 | [The reviewers have a committed baseline score](../../.scratch/live-proving/issues/02-reviewer-baseline-scores.md) | agent | — |
| 03 | [The CI selftest takes under 8 minutes](../../.scratch/live-proving/issues/03-ci-selftest-under-eight-minutes.md) | agent | — |
| 04 | [Setup for Live trial 1](../../.scratch/live-proving/issues/04-live-trial-setup.md) | owner | 01, roci-owner-channel 04 |
| 05 | [Live trial 1](../../.scratch/live-proving/issues/05-live-trial-1.md) | owner, attended | 02, 04 |
| 06 | [Live trial 1's findings are fixed](../../.scratch/live-proving/issues/06-trial-1-findings-fixed.md) | agent | 05 |
| 07 | [What Live trial 2 needs in cosmos-transit-backend](../../.scratch/live-proving/issues/07-trial-2-prerequisites.md) | owner | 05 |
| 08 | [Live trial 2](../../.scratch/live-proving/issues/08-live-trial-2.md) | owner, attended | 06, 07 |
| 09 | [Live trial 2's findings are fixed, and the plan stops](../../.scratch/live-proving/issues/09-trial-2-findings-fixed.md) | agent | 08 |

Tickets that 01, 06 and 09 open for findings take the first free number from 10.

## Stop condition

The plan is finished when all five hold:

1. The selftest is green on macOS from `main`.
2. `evals/scores.json` is committed and `eval check` exits 0.
3. harness-completion 13 is `done`.
4. Live trial 2's P1 and P2 findings are fixed.
5. The CI selftest takes under 8 minutes.

## Parked

The seven P3 rows of the [JAC-6 plan](2026-12-jac-6-gap-closure.md) stay parked by its rule: a row comes back only if a run hits it again. A Live trial finding that matches one is recorded as that row, and then it is no longer parked.

## Testing decisions

- A Live trial is not a test the suite can run. What it finds is fixed under the suite: each fix ticket has a checker and a selftest on fakes, as in the JAC-6 plan's testing decisions.
- A Live trial names the commit it ran from, and the suite is green on macOS on that commit.
- Rows in `live-run-findings.md` hold no user name, home path, token, simulator UDID or private repo code.

## New glossary terms

Added to CONTEXT.md by this plan's PR: **Live trial**.

## Owner actions

- [x] Enter the Linear key in the Keychain and write Autopilot's config (ticket 04). Tower's token and `chat_id` are not needed (Q24).
- [x] Say what happens to Roci's `build-cairn` worker: it stays as it is (2026-12-29).
- [ ] Decide what happens to the local work that is not in `main`. Nothing here was changed:
  - branches `feat/pr-lifecycle` (8 commits, in the `.worktrees/pr-lifecycle` worktree), `feat/pr-lifecycle-docs` (8), `feat/pr-lifecycle-stale` (5), `feat/pr-lifecycle-repro` (2), `ticket/03-api-secrets-out-of-model-context` (3) and `ticket/04-tower-new-work-slack-run-linear-notice` (1). They look like earlier copies of work that merged from other branches
  - the dev checkout's old branch, `ticket/04-api-localhost-prove-redacted-auth`
  - three stashes from the Tower work, and a fourth made on 2026-12-29 that holds the discarded `pyver` patch and old ticket copies
  - the worktrees `01-tower-slack-check-once-ingest` and `ticket-02-tower-free-text-readonly-sonnet`, each with one uncommitted file, and `fix-selftest-macos`, whose changes are on `main` already (ticket 01)
  - `.scratch/deferred-capabilities/spec.md` in the dev checkout, a spec that `main` never had
- [ ] Find out whether Render deploys `cosmos-transit-backend` on a merge, then create the release branch and, if one is needed, plant the bug (ticket 07).

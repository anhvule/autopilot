# Roadmap: review quality (sensitive paths, security review, rounds, reviewer scores)

Source: grilling session (2026-12-14) that compared the harness with the owner's Notion note [Code review with AI](https://app.notion.com/p/436fdec3e6b181768136fcda4f657af3), which covers two John Kim talks and the Claude Code team's post on review. Checked against `main` (`1323364`). Vocabulary: [CONTEXT.md](../../CONTEXT.md). Sibling roadmap: [2026-12-pr-lifecycle-roadmap.md](2026-12-pr-lifecycle-roadmap.md).

Spec: [`.scratch/review-quality/spec.md`](../../.scratch/review-quality/spec.md). Tickets: [`.scratch/review-quality/issues/`](../../.scratch/review-quality/issues/). One ticket and one draft PR at a time; the next does not start until the prior one's boxes pass.

House rules stay: a rule that matters is a checker that exits non-zero, and every change ends with `python3 selftest.py` passing. Architecture stays [ADR 0001](../adr/0001-shared-core-plus-generated-stack-adapter.md) and [ADR 0002](../adr/0002-goal-first-runs-over-staged-pipeline.md).

**The idea taken from the note:** review depth follows what the change can break, and the change sets it, not its author. A reviewer is only as good as its score on known misses.

## Settled decisions

| # | Decision |
|---|---|
| Q1 | Scope: the review the harness performs in every repo, plus one ticket that gives this repo CI. This repo gets no wider review track of its own. |
| Q2 | When the diff touches a Sensitive path, Review depth rises to at least `read the risky files`. The Lane does not change. |
| Q3 | Security gets its own reviewer. It runs when a Risk area is declared or a Sensitive path changed, in either Lane. A script decides, and `done` enforces it. |
| Q4 | A Review round that is the third or later and ends with a P1/P2 open makes the run wait on the owner. An owner `fix` or a base merge resets the count. |
| Q5 | A Pre-existing finding goes to Needs you and does not block, at any severity. A script refuses the tag on a line the run added or changed. |
| Q6 | A small reviewer eval set is built now. Its score is tied to the reviewer files, so an unscored reviewer change fails the selftest. Rejecting a finding records why, and the scorecard counts the reasons per reviewer. |
| Q7 | Every required reviewer covers the final HEAD, not just one of them. |
| Q8 | `## Risk` gains `Undo:` and `Size:`. Both can only raise Review depth. Neither blocks delivery. |
| Q9 | This track goes before PR lifecycle tickets 03–07. |
| Q10 | New terms are defined below and added to CONTEXT.md by the PR that builds each one. No ADR: each decision is cheap to reverse. |

## Current state (facts, on `main` `1323364`)

| Area | Status now |
|---|---|
| Who sets the risk | `cmd_lane` (`harness.py:1148`) uses `--touches`, which the run declares, plus words in the contract. `risk.depth` (`risk.py:33`) uses the Lane and the `Risk areas:` line, which the run also writes. Neither looks at the changed paths, so a quick run that edits `auth/login.py` and declares nothing can say `skim`. |
| Path patterns | `AREA_PATHS` (`risk.py:16`) only picks files for an area already declared. It is too loose to be a trigger: `DesignSystem/Colors.swift` and `src/assign.ts` match `security` ("sign"), and `HomeViewModel.swift` matches `persistence`. CI workflows, `Dockerfile` and `hooks/guard.py` match nothing. |
| Rounds | "A third round only happens for an unresolved P1/P2" is prose in the build skill. No script counts rounds. The scorecard's `review_rounds` (`learn.py:351`) counts review files, so one full-lane round reads as 2. |
| Coverage of HEAD | `review_problems` (`harness.py:2241`) accepts any one `code` or `fresh` review at HEAD. In the full lane the other may be several commits old. |
| Security | No security reviewer. Neither reviewer prompt mentions security. `security` exists only as a Risk area. |
| Findings | Severity, file, line, summary, `tags`, `check`. Nothing says a bug is old, or lists its other instances. A rejection needs a note, but the scorecard does not count rejections. |
| Reviewer quality | A new review check must fire on its escape and stay quiet on two clean diffs (retro). An edit to `agents/*-reviewer.md` is scored by nothing. The only recorded review miss here is `tests/fixtures/reviews/jac-6-r4-f1.json`. |
| This repo's PRs | No CI. `selftest.py` is run by hand. The scripts import `fcntl`, so it needs macOS or Linux. |

## New terms (go into CONTEXT.md with their ticket)

**Sensitive path**: a changed path the owner always wants to read, matched by a glob from a short built-in list or the repo's config. It is found in the diff, unlike a Risk area, which the run declares.
_Avoid_: risky file, protected path

**Review round**: one pass of every required reviewer over one commit. The first reads the whole diff; later ones read only what changed since.
_Avoid_: review (for the round), iteration

**Pre-existing finding**: a review finding whose cause the run did not add or change. The owner is told and the PR is not blocked. Old code that this change newly breaks is not pre-existing.
_Avoid_: legacy bug, known-red (that is a failing check)

**Reviewer score**: how many planted bugs a reviewer caught and how many false alarms it raised on the eval set, recorded for one exact version of that reviewer.
_Avoid_: benchmark, accuracy

**Review depth** (existing term) changes in tickets 02 and 10: it is set from the Lane, the risk areas, Sensitive paths, whether the change can be undone, and its size.

## Order of work

| # | Ticket | Closes | Blocked by |
|---|---|---|---|
| 01 | [CI runs the selftest](../../.scratch/review-quality/issues/01-ci-runs-selftest.md) | This repo's PRs are checked by hand | — |
| 02 | [Sensitive paths](../../.scratch/review-quality/issues/02-sensitive-paths.md) | A run can talk its way down to `skim` | — |
| 03 | [Eval command](../../.scratch/review-quality/issues/03-eval-command.md) | Reviewer changes are unmeasured | — |
| 04 | [Full eval set and baseline](../../.scratch/review-quality/issues/04-eval-set-and-baseline.md) | There is no score to compare with | 03 |
| 05 | [Every required reviewer covers HEAD](../../.scratch/review-quality/issues/05-every-reviewer-covers-head.md) | A stale reviewer passes `done` | 04 |
| 06 | [Round cap](../../.scratch/review-quality/issues/06-round-cap.md) | Review can loop without end | 05 |
| 07 | [Pre-existing findings](../../.scratch/review-quality/issues/07-pre-existing-findings.md) | Old bugs block new work | 04 |
| 08 | [Rejection reasons](../../.scratch/review-quality/issues/08-rejection-reasons.md) | Reviewer noise is not counted | — |
| 09 | [Security reviewer](../../.scratch/review-quality/issues/09-security-reviewer.md) | Nobody is assigned to security | 02, 04, 05 |
| 10 | [Undo and Size lines](../../.scratch/review-quality/issues/10-undo-and-size.md) | The PR hides two things the reader needs | 02 |

"Blocked by" lists only what a ticket truly needs. The number order is the agreed order. 02 is second because it closes the gap this track was put first for. 04 comes before any prompt change, so that today's reviewers are the baseline.

05 and 06 come before PR lifecycle 05 (`harness sync`): that ticket needs a review of the merge delta, and should use the rounds built here and reset the count after the merge.

## Defaults chosen here (change them in the ticket)

- **Built-in Sensitive paths**, matched without regard to case: `.github/workflows/**`, `.gitlab-ci.yml`, `.circleci/**`, `Jenkinsfile`, `Dockerfile*`, `**/migrations/**`, `**/auth/**`, `**/auth.*`, `**/login.*`, `**/Fastfile`, `**/*.entitlements`. `[review] sensitive` in the repo's config adds to this list.
- **An eval case counts as caught** when a finding names the planted file within 5 lines of the bug, at the expected severity or higher. A P1 or P2 on a clean case is a false alarm.
- **The 1,000-line limit** for `Size:` ignores lock files and files marked `linguist-generated`. The line itself shows the full count.
- **Rejection reasons** are `wrong`, `intentional` and `not-worth-it`.

## Explicit non-goals (this roadmap)

| From the note | Why not |
|---|---|
| Two-person approval, trusted authors, CODEOWNERS | There is one approver, and every PR stays a draft until the owner acts. |
| Merge queue, staged release, feature flags | They belong to each product repo. |
| Several agents voting on each finding | Revisit when the rejection counts from 08 show that noise is a real problem. |
| A confidence score on the PR | A Proof is pass or `not-verified`, which is stricter. |
| `REVIEW.md` | `CLAUDE.md` and the learned review checks already cover it. |
| Nightly review of old code; a launch-readiness audit | Separate features. Revisit when this track has shipped. |
| Refusing a large PR | The code is finished by then. Splitting belongs in planning. |

## Known limits

- Planted bugs are easier than real ones. A Reviewer score shows that a change made a reviewer worse; it does not prove the reviewer is good.
- Models vary between runs, so a one-case drop may be chance. That is why a lower score can be accepted with a written reason.
- `Undo:` is written by the run. The checker sees that it is there, not that the steps work.

## Stop condition

Done when 01–10 are merged with their CONTEXT.md terms. Then look at the scorecards of the next five delivered runs: rounds per run, rejections by reason and escapes with layer `review`. Those numbers decide whether voting or a larger eval set is worth building.

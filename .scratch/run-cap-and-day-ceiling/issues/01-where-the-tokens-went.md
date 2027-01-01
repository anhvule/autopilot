# 01: The Scorecard and the scoreboard say where the tokens went, beside how good the run was

Status: ready-for-agent

**What to build:** Spec decisions 1, 2, 8 and 9. Today a Scorecard has one `tokens` total and the scoreboard prints output tokens per version.

- A Scorecard's `tokens` gains, beside the totals that stay as they are:
  - **by stretch**, as far as the run's own record can tell them apart: before the Lane is set, planning, building, each Review round, each fix round after a review, and what came after the claim (CI turns, owner fixes). What cannot be placed is `other`. The parts add up to the total.
  - **by model**, from the model each message names, with the run's own session and its subagents apart.
- The Verifier's own reviews stay apart, as `verifier_reviews` has them: they are not the run's.
- A Scorecard says whether its run was warned before its Run cap and whether it was stopped at one, when the Ledger knows (tickets 03 and 04 write that; until then the keys are absent).
- `harness scoreboard` gains:
  - **a block per kind of run** (quick, full, investigation): the runs, the median and the highest total, the median of each stretch and the median per Review round, and beside them the quality of those same runs: claims verified the first time out of claims made, P1 and P2 findings, escapes, owner touches. One line gives the cost of a verified delivery: the tokens of all runs of the kind, divided by those that were verified.
  - **warned and stopped runs against the rest**, with the same quality numbers. When the warned or stopped ones are verified the first time less often, one line says so. It decides nothing.
  - **the last 14 local days**: tokens per day, runs and Verifier reviews apart, the median day and the highest.
- `harness scoreboard --json` has the same numbers.
- An older Scorecard without the new parts still reads: it counts in the totals and is named as "parts unknown".

**Where it is today:** `skills/build/scripts/learn.py` `write_scorecard`, `transcript_tokens` (it already reads each message's `usage` and dedups by message id), the scoreboard at the end of that file; `verifier_reviews.cost`; the journal and the review records of a run folder for where a stretch begins. These are a reader's notes: check them against the code.

**Done when**

- [ ] On a run folder built by a test, with two Review rounds and one fix round, the stretches are right and add up, and the models are told apart.
- [ ] A Scorecard written before this ticket is read without an error, and the scoreboard says how many have no parts.
- [ ] The scoreboard of a fixture of six Scorecards of two kinds prints the blocks, and the cost of a verified delivery is right by hand.
- [ ] The 14 days are right for a fixture whose runs span two midnights.
- [ ] `python3 selftest.py --jobs 4` passes.

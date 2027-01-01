# 01: The Scorecard and the scoreboard say where the tokens went, beside how good the run was

Status: done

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

- [x] On a run folder built by a test, with two Review rounds and one fix round, the stretches are right and add up, and the models are told apart.
- [x] A Scorecard written before this ticket is read without an error, and the scoreboard says how many have no parts.
- [x] The scoreboard of a fixture of six Scorecards of two kinds prints the blocks, and the cost of a verified delivery is right by hand.
- [x] The 14 days are right for a fixture whose runs span two midnights.
- [x] `python3 selftest.py --jobs 4` passes.

## Decided

**What a Scorecard has now** (`skills/build/scripts/token_use.py`; every key is new, none is renamed or gone):

- `tokens.by_stretch`: `before_lane`, `planning`, `building`, `review_<n>`, `fix_<n>`, `proving`, `after_claim`, `other`. A
  stretch with no tokens is left out. `tokens.by_model`: each model, with `session` and `subagents` apart. `tokens.by_day`:
  each local day. Each of the three adds up to the total. Autopilot's count on each pass asks for the total alone.
- `kind`: `quick`, `full`, `investigation` or `unknown`. For an older Scorecard the scoreboard takes it from the run's state file.
- `claims`: `checked` and `verified_first`. `verifier_reviews.by_day`, with `reviews` and `uncounted` in each day.
- `cap_warned` and `cap_stopped`, only ever `true`, else absent. They come from `warned` and `capped` on the ticket in
  Autopilot's Ledger. `capped` is there today, so a run that was stopped shows it already. **Ticket 04 writes `warned`.**

**Where a stretch begins:**

- The Lane is its first journal line. An investigation has its Lane from `init`, so its Diagnosis is `planning`.
- Planning ends when `harness intent` first passes, or with the plan review when that is later. Nothing recorded that, so `intent`
  now writes one journal line, `intent accepted`. In a run from before, planning and building cannot be told apart: both are `other`.
- A Review round begins with the time of the commit it reads, and ends with its last recorded review. When that commit is gone from
  the repo, the time before its first record is `other`.
- `proving` is one stretch more than the ticket lists: from the last Review round to the claim. It can be told apart, and as `other`
  it would have hidden the checks, the Proofs and the PR.
- After the first claim everything is `after_claim`, later Review rounds too. "Median per Review round" is of the rounds before it.

**The scoreboard:**

- **`scoreboard --json` is still the list of Scorecards, and the blocks are in `scoreboard --json --totals`.** This differs from the
  ticket. The list has no place for a key, and turning it into an object would break who reads it, which this round's rules forbid.
  Each Scorecard in the list has its own new parts.
- "Verified the first time" counts the heads the Verifier judged, from its signed records, which a run cannot write. A Stale base and a
  reviewer that crashed do not count. A head that passed after the owner dismissed a finding counts as right the first time.
- The cost of a verified delivery leaves runs with unknown tokens out on both sides of the division.
- The median day is of the days that used any tokens, runs and Verifier reviews together. Days without any would pull it to 0.
- Two exact expectations in `test_learn.py` and `test_verifier_reviews.py` were extended by the new keys. Nothing was taken out.
- **The full suite**: 2228 tests in 71 files, all passed, on macOS with 4 jobs. No test had to be run again by itself.

## Known limits

- The days and the blocks come from Scorecards. A run that has none yet, or that was given up before a claim, is in neither.
  The days name the finished runs whose older Scorecard does not say when. `harness scorecard <T>` writes one again, with its
  parts, while its transcripts exist. Once they are gone it would write `unknown` over the old total.
- A full `checks` run between a commit and its review counts to the Review round.
- A session that worked on two tickets counts for both, as before.
- The day is the machine's local day when the Scorecard was written. `[day] timezone` comes with ticket 02.

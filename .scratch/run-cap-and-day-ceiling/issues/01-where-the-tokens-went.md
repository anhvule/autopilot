# 01: The Scorecard and the scoreboard say where the tokens went, beside how good the run was

Status: ready-for-agent

**What to build:** Spec, "Measure first" and "Cost is read beside quality". Today a Scorecard has one `tokens` total
and the scoreboard prints output tokens per version. Nobody can say which part of a run was dear, or whether a cheap
run was a worse one.

- A Scorecard's `tokens` gains a part for each stretch of the run, as far as the run's own record can tell them apart:
  before the Lane is set, planning, building, each review round, each fix round after a review, and what came after the
  claim (`--ci` turns, owner fixes). What cannot be placed is `other`, and the parts add up to the total. The keys that
  are there today stay, with the same meaning.
- The Verifier's own reviews are counted apart (`verifier_reviews` has their cost today): they are not the run's.
- `harness scoreboard` gains a block per Lane: the runs, the median and the highest total, the median of each part, and
  beside them the quality of those same runs: claims verified the first time out of claims made, P1 and P2 findings,
  escapes, owner touches. One line says the cost of a verified delivery: the tokens of all runs of the Lane, divided by
  those that were verified.
- `harness scoreboard --json` has the same numbers, for a program.
- An older Scorecard without the parts still reads: its run counts in the totals and is named as "parts unknown".

**Where it is today:** `skills/build/scripts/learn.py` `write_scorecard`, `transcript_tokens`, and the scoreboard at
the end of the file; `verifier_reviews.cost`; the journal and the review records of a run folder for where a stretch
begins. Check these against the code: they are a reader's notes.

**Done when**

- [ ] On a run folder built by a test, with two review rounds and one fix round, the parts are right and add up.
- [ ] A Scorecard written before this ticket is read without an error, and the scoreboard says how many have no parts.
- [ ] The scoreboard of a fixture of six Scorecards in two Lanes prints the block per Lane, and the cost of a verified
      delivery is right by hand.
- [ ] `python3 selftest.py --jobs 4` passes.

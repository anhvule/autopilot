# 26: Scorecards read the Verification

**What to build:** A Grade rests on evidence the run could not write, and the owner sees how often a run overstates. Before 0.7.73 `learn.write_scorecard` read the run folder, and took only the cost of the Verifier's reviews from the Verification. `harness verify` printed `OVERSTATED` when the run said its checks passed and they did not, and recorded nothing. Stories 39 and 40, which no ticket had.

Found in the review of the whole branch before its PR into `main`, on 2026-12-28. ADR 0007 said this was built, and was corrected then.

**Blocked by:** None. Not needed for the PR into `main`.

**Status:** done

**Decided by the owner, 2026-12-28:**

- An Overstatement lowers no Grade. It is counted and listed apart, so Grades stay comparable with older runs.
- Only a false result counts: a check, a Proof, the test count, a `[done] extra` command or an adapter gate. Not a reviewer's finding, not the PR's wording, and not removed tests or breaks that wait for approval.
- With no passing Verification a Scorecard keeps the run's own numbers, marked as unverified, and the scoreboard counts those runs apart.

- [x] A Scorecard takes from the passing Verification what the Verifier decided, and says when there is none
- [x] A difference between the run's claim and the Verification is recorded as an Escape of layer `run`
- [x] Older Scorecards stay readable, and no Grade of theirs changes
- [x] ADR 0007 says it is built
- [x] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

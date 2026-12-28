# 26: Scorecards read the Verification

**What to build:** A Grade rests on evidence the run could not write, and the owner sees how often a run overstates. Today `learn.write_scorecard` reads the run folder, and takes only the cost of the Verifier's reviews from the Verification. `harness verify` prints `OVERSTATED` when the run said its checks passed and they did not, and records nothing. Stories 39 and 40, which no ticket had.

Found in the review of the whole branch before its PR into `main`, on 2026-12-28. ADR 0007 said this was built, and now says it is not.

**Blocked by:** None. Not needed for the PR into `main`.

**Status:** needs-triage

- [ ] A Scorecard takes from the passing Verification what the Verifier decided, and says when there is none
- [ ] A difference between the run's claim and the Verification is recorded as an Escape of layer `run`
- [ ] Older Scorecards stay readable, and no Grade of theirs changes
- [ ] ADR 0007 says it is built
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

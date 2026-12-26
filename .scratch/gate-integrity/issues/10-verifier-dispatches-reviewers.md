# 10: Verifier dispatches reviewers

**What to build:** A review counts because the Verifier ran it. The Verifier dispatches the reviewers the Lane requires, headless, with the inputs a run gives them. A failed Verification returns the findings to the run as a Review round. Stories 32–34.

**Blocked by:** 04, 08

**Status:** ready-for-agent

- [ ] The Verifier runs every required reviewer on the PR head and stores their findings in the Verification
- [ ] An open P1/P2 from the Verifier fails Verification, returns the run to running, and counts as a Review round toward the cap
- [ ] The run's own review records no longer gate delivery; `done` still requires them so the inner loop stays
- [ ] A reviewer that crashes or writes broken output is an error, never a pass
- [ ] The cost of a Verifier review is recorded on the Scorecard
- [ ] A selftest with a forged review file and a planted bug fails Verification
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

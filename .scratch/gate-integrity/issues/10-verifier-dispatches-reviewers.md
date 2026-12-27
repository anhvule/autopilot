# 10: Verifier dispatches reviewers

**What to build:** A review counts because the Verifier ran it. The Verifier dispatches the reviewers the Lane requires, headless, with the inputs a run gives them. A failed Verification returns the findings to the run as a Review round. Stories 32–34.

**Blocked by:** 04, 08

**Status:** done

- [x] The Verifier runs every required reviewer on the PR head and stores their findings in the Verification
- [x] An open P1/P2 from the Verifier fails Verification, returns the run to running, and counts as a Review round toward the cap
- [x] The run's own review records no longer gate delivery; `done` still requires them so the inner loop stays
- [x] A reviewer that crashes or writes broken output is an error, never a pass
- [x] The cost of a Verifier review is recorded on the Scorecard
- [x] A selftest with a forged review file and a planted bug fails Verification
- [x] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

## Comments

**2026-12-27, the owner's answers before the work started:**

- A run's rejection of a finding counts for nothing in a Verification. The Verifier's reviewers start cold and are not shown it. Only the owner dismisses a finding of theirs.
- The Verifier follows the run's Lane. A run that understates its Lane therefore gets only the fresh-eyes reviewer; security is decided again from the PR's diff.
- On a later head the reviewers read the new commits and check their open findings. A rebase means the whole diff again.

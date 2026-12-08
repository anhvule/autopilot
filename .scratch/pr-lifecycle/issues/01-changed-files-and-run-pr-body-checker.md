# 01: Changed-files query and a PR-body checker that reads the Run

**What to build:** A behavior-preserving prefactor that makes tickets 02, 04 and 06 easy. Today the run's changed files since the merge base with the remote base are worked out inline in the flaky-test gate, and the PR-body checker takes a growing argument list (intent items, waived ids, flaky tests) at four call sites, Forward-port included. After this ticket there is one query for "files this run changed, measured from the merge base" and the PR-body checker takes the Run plus the body and reads what it needs itself. Nothing an owner or a run sees changes.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] One shared query returns the run's changed files measured from the merge base with the remote base, falling back to the recorded base sha when there is no merge base
- [ ] The flaky-test gate uses the shared query and keeps its current behavior, including after a merge of a newer base
- [ ] The PR-body checker takes the Run and the body; `pr`, `done` and both Forward-port call sites use the new form, and no caller still passes intent items, waived ids or flaky tests
- [ ] Existing PR-body refusals print the same lines as before
- [ ] `python3 selftest.py` passes with no test changed except where a test called the old signature directly

# 12: Ci runs the model free verifier

**What to build:** A PR shows a check the owner did not start. A workflow the harness can install runs the Verifier's checks and Proof replay, with no model, key or secret. Story 29.

**Blocked by:** 09

**Status:** ready-for-agent

- [ ] `harness-init` offers the workflow and writes it only on yes
- [ ] The workflow runs checks and replay on the PR head and fails when either fails
- [ ] It needs no secret and prints no evidence that could hold one
- [ ] The Verifier treats a passing CI run on the same head as its checks and replay result, and still dispatches reviewers itself
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

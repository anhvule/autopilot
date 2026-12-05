# 15: Flaky tests are recorded, not absorbed

**What to build:** Gap T10 (plan Q16). `ENV_FLAKY` gets one free retry (`harness.py:1012-1018`), and a pass resets it. A test that fails once and passes once is a flaky test, not an environment problem. When a retry turns a failure into a pass, record the failing test names (taken from the adapter's output) as flaky, in the journal and in `verify/flaky.jsonl`. The handoff, the PR body and `done` list them. `done` refuses only when a flaky test was added or changed by this run, judged from the run's diff against base.

**Blocked by:** None.

**Status:** ready-for-agent

- [ ] A fake check that fails then passes writes a flaky row with the test name
- [ ] `done` lists the flaky test and passes when the test is not in the run's diff
- [ ] `done` refuses when the flaky test's file was added or changed by the run
- [ ] The handoff and the PR body name flaky tests
- [ ] **Flaky test** is in CONTEXT.md
- [ ] `python3 selftest.py` passes

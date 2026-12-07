# 15: Flaky tests are recorded, not absorbed

**What to build:** Gap T10 (plan Q16). `ENV_FLAKY` gets one free retry (`harness.py:1012-1018`), and a pass resets it. A test that fails once and passes once is a flaky test, not an environment problem. When a retry turns a failure into a pass, record the failing test names (taken from the adapter's output) as flaky, in the journal and in `verify/flaky.jsonl`. The handoff, the PR body and `done` list them. `done` refuses only when a flaky test was added or changed by this run, judged from the run's diff against base.

**Blocked by:** None.

**Status:** done

Shipped in anhvule/autopilot#68 (0.7.14); this label was closed out later. A failure that passes on the same build is written to `verify/flaky.jsonl`; `done` refuses only when the run changed that test's file.

- [x] A fake check that fails then passes writes a flaky row with the test name
- [x] `done` lists the flaky test and passes when the test is not in the run's diff
- [x] `done` refuses when the flaky test's file was added or changed by the run
- [x] The handoff and the PR body name flaky tests
- [x] **Flaky test** is in CONTEXT.md
- [x] `python3 selftest.py` passes — close-out run on `main`, macOS Python 3.12: 715 run, 2 failed (`test_ios.OtpTyping` killed-status, `test_plugin_freshness` main-worktree path), both known on `main`.

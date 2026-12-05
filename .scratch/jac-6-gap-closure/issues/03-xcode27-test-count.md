# 03: Xcode 27 fixture and test-count regex

**What to build:** Gaps G5 and T6 (plan Q7). The iOS default `tests_ran_regex` (`adapters/ios.py:200`, `Executed |Test run with`) matches nothing in real Xcode 27.2 output, which has only `Test case '…' passed on '…'` and `… failed on …` lines. Main's tests use hand-typed strings. Add a fixture captured from JAC-6's `check-test.log` (unit and UI tests, parallel clones), scrubbed of user names, home paths and simulator UDIDs. Change the default count so it counts `Test case '…' (passed|failed)` lines when no summary line is present. A summary line still wins when there is one. A test case reported once per clone is counted once.

**Blocked by:** None.

**Status:** ready-for-agent

- [ ] `tests/fixtures/ios/xcode27-test-without-building.log` exists and contains no user name, home path or UDID
- [ ] The default count on that fixture equals the number of distinct test cases in it
- [ ] The existing `Executed N tests` and `Test run with N tests` cases still count as before
- [ ] A log with failures counts the failed cases as run
- [ ] `python3 selftest.py` passes

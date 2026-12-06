# 03: Xcode 27 fixture and test-count regex

**What to build:** Gaps G5 and T6 (plan Q7). The iOS default `tests_ran_regex` (`adapters/ios.py:200`, `Executed |Test run with`) matches nothing in real Xcode 27.2 output, which has only `Test case '…' passed on '…'` and `… failed on …` lines. Main's tests use hand-typed strings. Add a fixture captured from JAC-6's `check-test.log` (unit and UI tests, parallel clones), scrubbed of user names, home paths and simulator UDIDs. Change the default count so it counts `Test case '…' (passed|failed)` lines when no summary line is present. A summary line still wins when there is one. A test case reported once per clone is counted once.

**Blocked by:** None.

**Status:** done

`ios.count_tests` keeps the summary sum (`Executed N tests` plus `Test run with N tests`), including a summary of 0, which still wins over case lines. When the log has no summary line, each distinct `Test case '…' passed|failed` name counts once, so a clone repeat is not a second test and a failure counts as run. A configured regex still replaces that and is counted as written. The case alternative is non-capturing, so `generic.count_tests` on that pattern still returns 0; ticket 04 has to call the iOS counter. The fixture is the JAC-6 suite (23 Swift Testing tests and 3 XCUITests from Spendly `harness/jac-6`) in the Xcode 27 line shape, with the three UI tests repeated on Clone 2. Spendly's `task/JAC-6/logs/check-test.log` is not in the repo, so this is rebuilt from that suite and the gap notes, with no user name, home path or simulator UDID. The test pins the count at those 26 names. The version is now `0.7.2`.

- [x] `tests/fixtures/ios/xcode27-test-without-building.log` exists and contains no user name, home path or UDID
- [x] The default count on that fixture equals the number of distinct test cases in it
- [x] The existing `Executed N tests` and `Test run with N tests` cases still count as before
- [x] A log with failures counts the failed cases as run
- [x] `python3 selftest.py` passes — Linux Python 3.12: 553 passed, 11 failed, before the review fix added one `TestCount` case. The 11 are `test_entry_launcher`, which stop in setUp because this machine has no Python older than 3.11 (ticket 01). `tests/test_ios.py` `TestCount`: 12 passed.

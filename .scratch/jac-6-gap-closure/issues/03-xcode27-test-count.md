# 03: Xcode 27 fixture and test-count regex

**What to build:** Gaps G5 and T6 (plan Q7). The iOS default `tests_ran_regex` (`adapters/ios.py:200`, `Executed |Test run with`) matches nothing in real Xcode 27.2 output, which has only `Test case '…' passed on '…'` and `… failed on …` lines. Main's tests use hand-typed strings. Add a fixture captured from JAC-6's `check-test.log` (unit and UI tests, parallel clones), scrubbed of user names, home paths and simulator UDIDs. Change the default count so it counts `Test case '…' (passed|failed)` lines when no summary line is present. A summary line still wins when there is one. A test case reported once per clone is counted once.

**Blocked by:** None.

**Status:** done

The default `tests_ran_regex` is still one pattern, so a project can replace it. Summary lines (`Executed N tests`, `Test run with N tests`) are summed, including the Swift Testing case where `Executed 0` sits next to `Test run with N`. When a log has no summary line, each `Test case '…' passed|failed` line counts, and the same name on another clone counts once, including a name that contains an apostrophe. A summary wins over case lines, so the two are not added. A digit capture is a summary and any other capture is a name, so a copied default with a surrounding space or an extra alternative counts the cases instead of raising. A config that still has the old summary-only pattern is left as written.

`tests/fixtures/ios/xcode27-test-without-building.log` is the Xcode 27.2 `test-without-building` shape of Spendly JAC-6's `check-test.log`. That task log is not in the Spendly git repo, so the fixture is the 26 tests from commit `168d8c5` (23 Swift Testing, 3 XCUITest) written as `Test case '…' passed on 'Clone N of harness-JAC-6 (pid)'`, with two cases repeated on the other clone. It has no summary line, user name, home path, or simulator UDID. The plugin version is `0.7.2`.

- [x] `tests/fixtures/ios/xcode27-test-without-building.log` exists and contains no user name, home path or UDID
- [x] The default count on that fixture equals the number of distinct test cases in it
- [x] The existing `Executed N tests` and `Test run with N tests` cases still count as before
- [x] A log with failures counts the failed cases as run
- [x] `python3 selftest.py` passes — Linux Python 3.12: 560 passed, 11 failed. The 11 are `test_entry_launcher`, which stop in setUp because this machine has no Python older than 3.11 (ticket 01). `tests/test_ios.py` `Xcode27Count`, `TestCount` and `Detect`: 20 passed.

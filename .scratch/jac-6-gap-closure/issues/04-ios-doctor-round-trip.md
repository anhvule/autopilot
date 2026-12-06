# 04: iOS doctor: fixture check and `doctor --full`

**What to build:** Gap T7 (plan Q13). Doctor reported PASS on JAC-6's base with a regex that counted nothing, because `bootstrap.py:431` skips the round trip whenever the test command contains `{sim}`, which every iOS test command does.

1. Every `doctor` run on an iOS repo checks the configured `tests_ran_regex` against the bundled Xcode 27 fixture from ticket 03. If it captures nothing, that is a FAIL naming the setting and the fixture.
2. `doctor --full` resolves `{sim}` from the simulator pin, runs the real test round trip on base, saves the log under `.harness/doctor/`, and prints the count it captured. A count of 0, or no match, is a FAIL.
3. `harness-init` runs `doctor --full` once, at setup. Plain `doctor` stays fast.

**Blocked by:** 03 (needs the fixture).

**Status:** done

Every iOS `doctor` runs `tests_ran_regex` through the iOS counter on `tests/fixtures/ios/xcode27-test-without-building.log`. The old `Executed (\d+) tests?` captures nothing there and FAILs, naming the setting and the fixture. The default passes that check and does not create a simulator or write a round-trip log. `doctor --full` creates a simulator from the pin, substitutes its UDID for `{sim}` in typecheck and test, runs typecheck first (iOS tests are `test-without-building`), then the test command on a base worktree, saves `.harness/doctor/typecheck.log` and `.harness/doctor/round-trip.log`, and prints the count. A failed typecheck stops before the tests. A command that still contains `{sim}` or `{mock_port}` does not count as a pass. The simulator is shut down and deleted afterwards. A summary of 0 FAILs as `captured 0 tests`. A log the regex does not match FAILs as `matched nothing`. The simulator is deleted afterwards. The log is git-ignored (`.harness/doctor/`) and left out of backups. `harness-init` says to run `doctor --full` once at setup, and that plain `doctor` stays fast. The version is `0.7.3`.

- [x] With the old default regex configured, plain `doctor` FAILs on the fixture check
- [x] With the new default, plain `doctor` passes that check
- [x] `doctor --full` with a fake `xcodebuild` prints the captured count and saves the log
- [x] `doctor --full` FAILs when the fake output gives 0 or no match
- [x] The `harness-init` skill says to run `doctor --full` once
- [x] `python3 selftest.py` passes — Linux Python 3.12: 562 passed, 11 failed. The 11 are `test_entry_launcher`, which stop in setUp because this machine has no Python older than 3.11 (ticket 01).

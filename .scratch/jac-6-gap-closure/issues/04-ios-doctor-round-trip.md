# 04: iOS doctor: fixture check and `doctor --full`

**What to build:** Gap T7 (plan Q13). Doctor reported PASS on JAC-6's base with a regex that counted nothing, because `bootstrap.py:431` skips the round trip whenever the test command contains `{sim}`, which every iOS test command does.

1. Every `doctor` run on an iOS repo checks the configured `tests_ran_regex` against the bundled Xcode 27 fixture from ticket 03. If it captures nothing, that is a FAIL naming the setting and the fixture.
2. `doctor --full` resolves `{sim}` from the simulator pin, runs the real test round trip on base, saves the log under `.harness/doctor/`, and prints the count it captured. A count of 0, or no match, is a FAIL.
3. `harness-init` runs `doctor --full` once, at setup. Plain `doctor` stays fast.

**Blocked by:** 03 (needs the fixture).

**Status:** ready-for-agent

- [ ] With the old default regex configured, plain `doctor` FAILs on the fixture check
- [ ] With the new default, plain `doctor` passes that check
- [ ] `doctor --full` with a fake `xcodebuild` prints the captured count and saves the log
- [ ] `doctor --full` FAILs when the fake output gives 0 or no match
- [ ] The `harness-init` skill says to run `doctor --full` once
- [ ] `python3 selftest.py` passes

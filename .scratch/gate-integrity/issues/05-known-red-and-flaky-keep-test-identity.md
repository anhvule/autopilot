# 05: Known red and flaky keep test identity

**What to build:** A failure on the base can excuse only the same failure. A Known-red signature keeps the test's name, its disclosure names the check, and a Flaky test cannot be dropped by rewording a command. Stories 13, 14, 20.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Base failing `test_round_1` does not make a new failure in `test_round_2` Known-red
- [ ] Durations, addresses and line numbers are still normalised
- [ ] The handoff's Known-red disclosure must name each Known-red check; the word alone fails
- [ ] A retry-pass that names no test blocks `done`
- [ ] A pending failure survives a reworded command and a tree change that does not touch the failing test
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

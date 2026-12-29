# 03: The CI selftest takes under 8 minutes

**What to build:** The `selftest` job on `main` took between 11 and 15 minutes on its last five runs, and every ticket pays that. Measure first: `selftest.py --jobs N` already prints the slowest tests. Then cut the time by making the slowest suites faster or by running more of them at once. No test is removed, skipped or weakened (plan Q17).

This is the only structural work in this plan. Splitting `adapters/api.py` or `harness.py` waits for a Live trial finding that points there (plan Q7).

It touches none of the files the Reviewer scores cover, so it can run beside ticket 02.

**Blocked by:** None.

**Status:** ready-for-agent

- [ ] The ticket records the ten slowest tests before and after
- [ ] Three CI runs in a row on the PR finish the `selftest` job in under 8 minutes
- [ ] The number of tests that ran is the same as before, or higher
- [ ] `python3 selftest.py` passes on macOS too

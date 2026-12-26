# 18: Selftest runs in parallel

**What to build:** The suite finishes in about a third of the time. CI runs test files in parallel and prints the slowest tests. Story 51.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] `selftest.py --jobs N` runs test files in separate processes and fails if any fails
- [ ] CI uses it and prints the 20 slowest tests
- [ ] Tests that share a port, a home folder or a lock are isolated so parallel runs stay green
- [ ] The default with no flag is unchanged
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

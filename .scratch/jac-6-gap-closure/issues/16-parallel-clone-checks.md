# 16: Checks see parallel clones; new UI tests run in the full suite

**What to build:** Gap T9. JAC-6's new UI test passed in focused runs (`-only-testing`) and failed in the full suite, where Xcode runs on parallel simulator clones. `checks` caught it only because it runs the full suite last.

1. The iOS adapter reads the clone count from the test log (`Clone N of …`) and `checks` prints it. A failure that happens only on a clone is labelled as such.
2. The build skill says: a newly added UI test is run twice in the full-suite configuration before review.

**Blocked by:** 03 (uses the Xcode 27 fixture).

**Status:** ready-for-agent

- [ ] On the fixture, `checks` prints the clone count
- [ ] A fixture variant with a failure on a clone only is labelled clone-only
- [ ] The build skill has the full-suite rule for new UI tests
- [ ] `python3 selftest.py` passes

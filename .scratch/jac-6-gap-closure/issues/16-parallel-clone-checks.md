# 16: Checks see parallel clones; new UI tests run in the full suite

**What to build:** Gap T9. JAC-6's new UI test passed in focused runs (`-only-testing`) and failed in the full suite, where Xcode runs on parallel simulator clones. `checks` caught it only because it runs the full suite last.

1. The iOS adapter reads the clone count from the test log (`Clone N of …`) and `checks` prints it. A failure that happens only on a clone is labelled as such.
2. The build skill says: a newly added UI test is run twice in the full-suite configuration before review.

**Blocked by:** 03 (uses the Xcode 27 fixture).

**Status:** done

`checks` asks the adapter's `test_notes` hook for lines to print under the test result. The iOS one counts distinct `Clone N of …` numbers and prints `parallel clones: N`, and prints `clone-only failure: <name>` for a test whose every failed case line is on a clone. A log with no clone lines prints nothing. The fixture variant `xcode27-clone-only-failure.log` fails one UI test on Clone 2. The build skill requires two full-suite runs of a new UI test before review. The version is `0.7.15`.

- [x] On the fixture, `checks` prints the clone count
- [x] A fixture variant with a failure on a clone only is labelled clone-only
- [x] The build skill has the full-suite rule for new UI tests
- [ ] `python3 selftest.py` passes — macOS: 698 ran, 696 passed. The 2 failures also happen on `origin/main` (`OtpTyping` killed-command exit status; `DoctorPluginFreshness` `/var` vs `/private/var`).

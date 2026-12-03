# 06: iOS: zero or unknown tests fail

**What to build:** Roadmap capability 2, done-when 2. On the iOS adapter, a test run whose executed-test count is 0, **or cannot be read**, fails the checks. The default count patterns read both XCTest and Swift Testing summaries; the config can still override them. The design, media and tx gates still fail when they should.

**Blocked by:** 01 (Green suite on macOS).

**Status:** ready-for-review

- [x] "Executed 0 tests" fails
- [x] Test output with no recognisable count fails
- [x] A Swift Testing-only pass with tests passes; a normal XCTest pass passes
- [x] Design, media and tx gate tests still fail in their failing cases
- [x] No slot pool, OTA or perf skills, or staged router
- [x] Tested through the harness CLI with a fake test command (test point B)
- [ ] `python3 selftest.py` passes

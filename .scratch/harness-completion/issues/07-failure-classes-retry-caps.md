# 07: Failure classes and retry caps

**What to build:** Gap analysis S5 (plan Q19). Every failure in `checks` or `prove --cmd` is recorded in run state with a **failure class**. By default that is the class of its step (build, test, lint, server); an optional adapter hook may refine it. Each class has a **retry cap**:

| Class | Cap |
|---|---|
| `BUILD_FAIL`, `TEST_FAIL`, `RUNTIME_BROKEN` | 2 retries: the third failure in a row stops |
| `LINT` | none |
| `ENV_FLAKY` | one free retry that does not count |
| `ENV_BLOCKED` | that step stops and records why; other steps go on |
| `UNVERIFIABLE` | the item becomes `not verified` (and meets ticket 06's waiver rule if it is a risk item) |

A pass resets its class's count. At a cap the run sets `waiting: owner`, writes a Needs-you entry with the last evidence line, and exits non-zero. The handoff lists the failure history.

**Blocked by:** 06 (Risk areas and waivers): `UNVERIFIABLE` feeds its waiver rule, and both change the verify path.

**Status:** done

- [x] A fake test command failing three times in a row sets `waiting: owner` with a Needs-you entry on the third
- [x] Fail, pass, fail does not reach the cap
- [x] A lint failure repeated five times never stops the run
- [x] An `ENV_FLAKY` failure retried once does not count toward the cap
- [x] An adapter hook that reclassifies a failure is honoured
- [x] The handoff lists each class with its count
- [x] Tested through the harness CLI (test point B)
- [x] `python3 selftest.py` passes on Linux with Python 3.12: 471 tests, 0 failures

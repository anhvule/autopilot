# 04: The Reproduction is proven against the deployed ref

**What to build:** The run learns what is deployed and proves the Reproduction against it: the check must fail on the deployed ref and pass on the fixed tree. A revert of the culprit PR is a fix under the same rule.

**Blocked by:** 01, 02

**Status:** done

- [x] The deployed ref comes from the optional release config command, else the `--deployed <ref>` override (which wins), else a blocking question; the resolved sha is recorded in the run state and the Diagnosis
- [x] Repos without the new config keys keep working (compatibility rule)
- [x] `prove --reproduction` passes only when the command fails on the deployed ref and passes on HEAD, and keeps both logs as evidence
- [x] A command that passes on the deployed ref records `not-verified` with that reason, never pass
- [x] The deployed-ref run does not count as the run's build fingerprint (ADR 0005)
- [x] `done` for a `fix` run requires the Reproduction proven, or not-verified and disclosed
- [x] Selftests use a throwaway repo with a tagged deployed commit that has the bug; `python3 selftest.py` is green (785 tests; the 2 that fail also fail on main at a97ede8)

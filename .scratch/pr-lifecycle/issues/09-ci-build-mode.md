# 09: The `--ci` build mode

**What to build:** A run can be told to fix its own delivered PR's CI failure or conflict without that counting against the owner's Grade. `/harness:build <T> --ci` records a `ci-fix` event and follows the usual route: reproduce the CI failure locally where possible, fix, review the delta, prove again, `pr`, `done`. A conflict goes through `sync`. A fix that would change what the PR does is a blocking clarify question, never a decision. The grading function ignores `ci-fix`; the Scorecard and Retro count it, so repeated CI-only failures surface. See roadmap capability E step 2 and spec stories 53–57.

**Blocked by:** 05 (`harness sync` merges the base in)

**Status:** waiting-on-trigger

**Trigger:** the same as 08. Start this after 08 is done.

- [ ] `--ci` on a delivered run records a `ci-fix` event and resumes the route
- [ ] The Grade is unchanged by any number of `ci-fix` events
- [ ] The Scorecard counts `ci-fix` events and Retro's input includes them
- [ ] A conflict in `--ci` mode is resolved through `sync` with its conflict rules
- [ ] The build skill describes `--ci`, including that a behavior-changing fix is a blocking clarify question
- [ ] `--ci` on a run with no delivered PR is refused with a usage error
- [ ] Selftests cover the event, the Grade and the refusal; `python3 selftest.py` passes; plugin version bumped

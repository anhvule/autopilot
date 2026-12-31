# 01: A check that did not run is not a failure

**What to build:** Spec decision 7; findings rows 11 and 29. A command the shell refused, or one that executed no test, is recorded today as a failed test step: it counted towards the Retry cap twice, and the Verifier refused a claim because the base's tests "could not be counted" once.

- A check whose command did not get to judge the code is recorded as "did not run" (glossary: Did not run), with the first error line as its evidence. Decide how it is told apart; the code already does so in three places for other purposes, and one rule should serve all.
- It never counts towards a Retry cap, before or after the owner cleared one. A real failure counts as today, and the count still goes on after a clear.
- The run tries the same command once more by itself. If it still does not run, the stop says "the command did not run" with that line, never TEST_FAIL.
- The Verifier tries the base's test count once more before it refuses. A refusal then says the command did not run on the base and names the log.
- A log format that the `tests_ran_regex` cannot read (a flag that changes it) is this case, not zero tests.

**Where it is today:** `skills/build/scripts/core.py` `run_command` (0 tests becomes exit 1) and `classify_failure`; `skills/build/scripts/harness.py` `RETRY_CAP`, `apply_failure`, `retry_cap_refusal`, `write_needs_you`, `cmd_checks`, `cmd_prove`; `skills/build/scripts/recheck.py` `count` and `skills/build/scripts/suite_count.py` `on_base`. Already separate "could not run": `skills/build/scripts/diagnosis.py` `run_on_ref`, `skills/build/scripts/bootstrap.py` `run_on_base`, `skills/build/scripts/replay.py` `NotShown`.

**Blocked by:** None

**Status:** ready-for-agent

- [ ] A shell syntax error and a zero-test run are each recorded as did not run, with a test for each
- [ ] Neither moves the Retry cap count, also right after a clear
- [ ] One automatic retry, then a stop whose words say what happened
- [ ] The Verifier retries the base count once; a second miss refuses with the plain words
- [ ] A real test failure behaves exactly as before, in every existing test
- [ ] `python3 selftest.py` is green
- [ ] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2

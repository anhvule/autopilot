# 01: A check that did not run is not a failure

**What to build:** Spec decision 7; findings rows 11 and 29. A command the shell refused, or one that executed no test, is recorded today as a failed test step: it counted towards the Retry cap twice, and the Verifier refused a claim because the base's tests "could not be counted" once.

- A check whose command did not get to judge the code is recorded as "did not run" (glossary: Did not run), with the first error line as its evidence. Decide how it is told apart; the code already does so in three places for other purposes, and one rule should serve all.
- It never counts towards a Retry cap, before or after the owner cleared one. A real failure counts as today, and the count still goes on after a clear.
- The run tries the same command once more by itself. If it still does not run, the stop says "the command did not run" with that line, never TEST_FAIL.
- The Verifier tries the base's test count once more before it refuses. A refusal then says the command did not run on the base and names the log.
- A log format that the `tests_ran_regex` cannot read (a flag that changes it) is this case, not zero tests.

**Where it is today:** `skills/build/scripts/core.py` `run_command` (0 tests becomes exit 1) and `classify_failure`; `skills/build/scripts/harness.py` `RETRY_CAP`, `apply_failure`, `retry_cap_refusal`, `write_needs_you`, `cmd_checks`, `cmd_prove`; `skills/build/scripts/recheck.py` `count` and `skills/build/scripts/suite_count.py` `on_base`. Already separate "could not run": `skills/build/scripts/diagnosis.py` `run_on_ref`, `skills/build/scripts/bootstrap.py` `run_on_base`, `skills/build/scripts/replay.py` `NotShown`.

**Blocked by:** None

**Status:** ready-for-human (built; the last box needs the overseer and trial 2)

- [x] A shell syntax error and a zero-test run are each recorded as did not run, with a test for each
- [x] Neither moves the Retry cap count, also right after a clear
- [x] One automatic retry, then a stop whose words say what happened
- [x] The Verifier retries the base count once; a second miss refuses with the plain words
- [x] A real test failure behaves exactly as before, in every existing test
- [x] `python3 selftest.py` is green
- [x] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2

## Decided

- **One rule, in one place.** `core.run_command` puts `did_not_run` (the first error line) in its result when the shell refused the command (exit 126 or 127, or `/bin/sh -n` does not accept its text) or no test was executed (0 counted after a clean exit, or the runner itself says 0 or "no tests ran"). `checks`, `prove`, the flaky record, `diagnosis.run_on_ref`, `replay.NotShown`, doctor's round trip and the Verifier read that key.
- **A command that fails and prints no count is still TEST_FAIL.** A test file that does not compile looks like that, and the existing Retry cap tests hold it.
- **A class the adapter names wins.** Output with `failure-class: ENV_BLOCKED` is that, also with 0 tests.
- **The stop does not wait on the owner.** After the second try `checks` and `prove` exit 1 with `the command did not run, tried twice: <line>`, and the run fixes its command. The ticket's word "stop" could also mean an owner wait. That would send the owner to a terminal for one wrong quote, sooner than the three in a row of today, and the spec is there to remove such trips.
- **How it is recorded.** A journal line, and `did_not_run` in the row of `checks.json` or `proofs.jsonl`. The proof's `result` stays `fail`, because the item is not proven and readers know only the three values. No `fail_` key is written. The `FAIL test (0 tests ran)` words stay, with the new ones after them.
- **The Verifier** runs the base's tests again whenever the first try gave no count, whatever the exit, and keeps both logs (`test-base.log`, `test-base-again.log`). A refusal quotes the line and names the second log. `harness ci` prints the words but not the line, because it never shows what a command printed.
- **`run-files.md` is not changed.** It says that a *failed* step records a class, which is still true, and a change there puts the Reviewer scores out of date. `proving.md` says what did not run means.

## What differs

- A check or Proof that did not run on the PR head still fails the Verification, but is no Overstatement any more: nothing was found false.
- A try of an investigation whose command the shell refused was recorded as `reproduced` for an `api` check. It is `could not run` now.
- A result that did not run is not fed to the flaky record. Before, a wrong command and then a pass on the same build could look like a flaky test.

## Shown by

- `tests/test_did_not_run.py`, three classes in `tests/test_recheck.py` and one case in `tests/test_ladder.py`, committed first and seen to fail. No existing assertion was changed or removed.
- The full suite: 2050 tests, OK, on macOS with 4 jobs. No test had to be run again by itself. Version 0.7.102.
- Open: the last box. The overseer opens the pull request after a review, and trial 2 shows it live.

## Known limits

- **Nothing in the harness ends a run that repeats a broken command.** It counts towards no cap, so only Autopilot's run cap ends it.
- A runner that prints a total of 0 when a test file does not load (jest's `Tests: 0 total`) is read as did not run. The line it quotes names the error.
- A failing suite in a log format the regex cannot read is TEST_FAIL, as today.
- A shell error that is the same on the base can still be made known-red with `--baseline`, as today.
- The run's own `done` counts the base once, as before. Only the Verifier tries again.
- Why Xcode ran no test on the base in row 29 is still not known.

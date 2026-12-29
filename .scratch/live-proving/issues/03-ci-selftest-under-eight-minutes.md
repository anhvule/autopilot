# 03: The CI selftest takes under 8 minutes

**What to build:** The `selftest` job on `main` took between 11 and 15 minutes on its last five runs, and every ticket pays that. Measure first: `selftest.py --jobs N` already prints the slowest tests. Then cut the time by making the slowest suites faster or by running more of them at once. No test is removed, skipped or weakened (plan Q17).

This is the only structural work in this plan. Splitting `adapters/api.py` or `harness.py` waits for a Live trial finding that points there (plan Q7).

It touches none of the files the Reviewer scores cover, so it can run beside ticket 02.

**Blocked by:** None.

**Status:** done

- [x] The ticket records the ten slowest tests before and after
- [x] Three CI runs in a row on the PR finish the `selftest` job in under 8 minutes
- [x] The number of tests that ran is the same as before, or higher
- [x] `python3 selftest.py` passes on macOS too

Three attempts of [CI run 52488247197](https://github.com/anhvule/autopilot/actions/runs/52488247197), one after another on `b14e22f`, all passed. The whole run took 3 min 22 s, 4 min 14 s and 4 min 1 s; the slowest shard took 167 s, 231 s and 219 s. Each ran 1657 tests: the 1654 here, and the three that ticket 01 had put on `main`.

## Where the time went

Nearly all of it is process starts, not waits. In the slow files most tests first replay a whole run, from `init` to `done`, which is about ten starts of `harness.py`. Here one such set-up took 6.1 s, and a copy of what it leaves took 0.05 s. CI also sets `PYTHONDONTWRITEBYTECODE`, so a start compiled the plugin's modules again: 0.36 s against 0.22 s.

## What was decided

- **A set-up step is made once and copied.** `@remembered` in `tests/support.py` runs a step once in a test process. After that it copies what the step left, but only when every file, mode, environment variable, argument, attribute of the test and attribute or helper of its class is the same as the first time. Anything else runs the step. A step that changes more than files is refused, and so is a test attribute that cannot be compared, unless its name starts with `_`. Each test still gets its own files.
- **A closed Repo's folder path goes to the next Repo.** A run's files hold absolute paths, so a copy is only right in the same place. Two open Repos never share one.
- **`selftest.py` compiles the plugin once before the tests.** That writes `__pycache__` folders, which git ignores, also when `PYTHONDONTWRITEBYTECODE` is set.
- **CI has three shards.** `--shard K/N` splits the files `selftest.py` finds, by size. The `selftest` job is still the one to require. It fails unless every shard's result is `success` and the reports (`--total`) hold every test file once, all passed, none without a test. It prints the number of tests over all shards.

No test was removed, skipped or weakened, and no assertion was dropped. 1654 tests are there, against 1636: the 18 new ones are for the shards, the CI jobs and `@remembered`.

## Figures

All on the same Mac (10 cores, Python 3.15.3), with 4 jobs and `PYTHONDONTWRITEBYTECODE=1`. Other work was running, and the load differed, so the two full runs do not compare exactly.

| | Tests | Time | Load average (1 min), start and end |
|---|---|---|---|
| Before, full suite (`81a0cd7`) | 1636 | 1710.5 s | 21 and 63 |
| After, full suite | 1650 | 872.4 s | 64 and 13 |
| After the review's fixes, full suite (`b14e22f`) | 1654 | 729.2 s | not noted |
| After, shard 1 of 3 | 537 | 247.3 s | 11 at the start |
| After, shard 2 of 3 | 589 | 311.7 s | 11 at the start |
| After, shard 3 of 3 | 524 | 192.8 s | 9 at the start |

Old and new at the same moment, 2 jobs each, so under the same load: `test_ci_fix` 381.1 s and 143.6 s, `test_sync` 266.6 s and 96.3 s.

Expected in CI, from the last run on `main` (52459548692, 837.5 s): the shards were expected to take about 2 to 3 minutes. They took 2 to 4 (see the CI box above). If the faster set-up gained nothing there, the slowest would take 321 s. Both leave out checkout, Python and the last job, which were not measured.

The ten slowest tests on this Mac, in seconds:

| Before | Test | After | Test |
|---|---|---|---|
| 58.14 | `test_verifier_reviews.BrokenReviewer.test_a_crash_or_broken_output_is_an_error_and_never_a_pass` | 45.39 | `test_recheck.Ios.test_a_check_on_mock_port_and_the_gates` |
| 51.70 | `test_recheck.Ios.test_a_check_on_mock_port_and_the_gates` | 38.85 | `test_verifier_reviews.BrokenReviewer.test_a_crash_or_broken_output_is_an_error_and_never_a_pass` |
| 35.72 | `test_verifier.Proofs.test_what_cannot_be_replayed_is_run_attested_and_the_pr_has_to_say_so` | 22.35 | `test_verifier.Proofs.test_what_cannot_be_replayed_is_run_attested_and_the_pr_has_to_say_so` |
| 27.82 | `test_owner_fix.TwoFixes.test_each_is_pinned_and_reproduced_on_its_own` | 19.76 | `test_recheck.Api.test_a_forged_contract_diff_fails` |
| 26.46 | `test_ios.TapGuard.test_indirect_shell_allowed_outside_an_ios_run` | 19.03 | `test_ios.TapGuard.test_indirect_shell_allowed_outside_an_ios_run` |
| 25.75 | `test_owner_fix.Synced.test_a_sync_moves_no_pin_and_asks_for_the_reproduction_again` | 17.95 | `test_verifier.Proofs.test_a_proof_whose_command_fails_on_the_pr_head_names_the_item` |
| 24.91 | `test_owner_fix.Verified.test_damaged_rows_count_as_none_and_can_be_proven_again` | 15.62 | `test_docs_pass.Malformed.test_it_fails_with_a_plain_message` |
| 24.59 | `test_recheck.Api.test_a_forged_contract_diff_fails` | 15.46 | `test_ci.NotCounted.test_a_result_line_that_is_missing_doubled_or_about_something_else` |
| 24.48 | `test_docs_pass.Waivers.test_no_reason_or_another_doc_does_not` | 14.84 | `test_recheck.Api.test_a_check_on_port_runs_against_the_verifiers_servers` |
| 23.97 | `test_stale_base.Verify.test_it_counts_no_review_round_however_often_it_happens` | 14.49 | `test_owner_fix.CountedCI.test_a_forged_one_is_still_sent_back` |

## Known limits

- The slowest tests are now those that verify many times in one test. What is left is mostly `harness.py` starting: about 160 ms each here, of which Python alone is 24 ms and compiling `harness.py` itself is 20 ms, because Python never caches the script it is started with. Only product code could change that, so it was left.
- Two tests in `test_api.py` wait out the API adapter's 8 s health limit (`HEALTH_TIMEOUT_S`). That is product code too.
- A remembered step sees no state outside its Repo's folder and environment, such as a live process. A step that starts one must not be marked.
- The files are split by size, not by time. A shard can take about a minute longer than another.

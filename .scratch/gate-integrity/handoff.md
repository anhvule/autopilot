# Gate integrity: handoff between sessions

Read this, then `spec.md`, then only the tickets in your batch. Work a small batch, commit one ticket at a time, push, and update this file.

## Where it stands

| Ticket | State |
|---|---|
| 01–05, 18, 19 | done, one commit each |
| 06–17, 20–22 | not started |

18 and 19 came first because neither is blocked and both help the rest: a faster suite, and a core module for new code to import.

**Next batch:** 06, 07, which finish milestone M1.

After that: 08 → 09, 10, 11, 13 → 12. Also open now, in any order: 14, 15, 16, 17, 20 (then 21, 22). Doing 20 before 08 would save migrating the Verifier's new modules later.

## What the next session can rely on

- **`skills/build/scripts/core.py`** holds git, config, `Run`, flat state, contract and intent parsing, clarify reads, worktrees, adapter lookup, `run_command` and proof reads. It imports no sibling (`tests/test_core.py`). New modules should import it instead of taking the `h` handle. `harness.py` still re-exports its names until ticket 20.
- **`core.SCRIPT_OWNED`** is the one list of script-owned keys, with the command that owns each. Add a key there when a command starts writing one. `state --set` refuses the whole call when any key is owned. When 11 lands, check the command each owner key names.
- **`--retry-blocked`** on `checks` and `prove` is new. Before 02, the documented way to retry an `ENV_BLOCKED` step was to clear its key by hand, which `--set` now refuses.
- **`core.load_adapter(name)`** and `core.adapter_problem(name)` read `adapters.NAMES`. Ticket 21's registry replaces that tuple.
- **`Repo.force_state(key=…)`** in `tests/support.py` writes `state.yaml` directly, for a test that needs a state no command reaches.

## Choices made that the tickets left open

- The list also covers keys the spec does not name but a gate reads: the run's identity and `base_sha`, `contract`, `hub_slug` (it picks the clarify file), `pr`, `fail_*`, `known_red_*`, Size, undo and `tx_*`.
- With an unknown adapter the guard refuses every call in that repo, edits to the config included. The owner fixes the name by hand, or runs `bootstrap --adapter`. `doctor` prints the problem and exits 2.
- The session-end hook exits 2 when the harness cannot load, and 0 otherwise. ADR 0004 says why.

Added by 03–05:

- **`review_rounds.required(state)`** reads the stored Lane and raises when none is decided. `LifecycleBase.start()` in the tests runs `lane`; a test with its own setup must run it before a review.
- **`core.release_wait(r)`** ends an answered wait. An open Retry cap becomes the wait again. Use it instead of clearing the waiting keys.
- **The owner's answers**, for ticket 11's tokens: `wait clear` answers a Retry cap and any plain owner wait. `another-round` and `fix` answer the round cap. `go` and `redirect` leave a Retry cap open; `stop` drops it.
- **`Run.tree_id()`** is the git tree of the files as they are, cached like `build_id()`.
- **`flaky.unsettled(r)`** and **`flaky.nameless(run_dir)`** feed the gate `no flaky test from this run`.

Choices made in 03–05 that the tickets left open:

- 03: no separate rank key is stored. The rank comes from `lane` and `lane_reason`, and an escalation stays on record when a later call also decides full. `lane_touches` is still replaced by a second accepted call, so a full run can drop `migration` that way. No ticket covers that yet.
- 04: a round also ends when every required reviewer has covered the same number of commits, so the cap fires when reviewers never meet on one commit. In the extra round each reviewer gets one more commit. A refused `checks` or `prove` exits 3, like the cap itself. An answered Retry cap allows one try, and the count goes on.
- 05, signature: passed, skipped and total counts are normalised as well as the three the ticket names. Otherwise adding one test would break every Known-red. Failed counts stay.
- 05, tree change: a pending failure survives any change except one to the failing test's own file, and then needs the same command to pass. That pass is recorded as flaky only on the same build, or when the changes are prose that no other file names. After any other code change it counts as a fix, because nothing can tell a real fix from an unrelated edit. So an unrelated code edit can still turn a flake into a fix.
- 05, no way out: a nameless retry-pass blocks `done` for good, as a flaky test the run changed already did. Only the owner can accept it, by deleting its row in `verify/flaky.jsonl`. An owner verb would be better; ticket 11 is the place.

## Pointers for 06 and 07, from reading the code (not yet tried)

- **06**: `selection()` in `harness.py` compares every word unless the command has `-only-testing:` selectors. `flaky.observe()` keys a pending failure by the command's words; it could use the same reduction once 06 has it.
- **07**: `pr_body_problems()` checks only WAIVED items for a PASS line. That is 06's; the Size count is in `risk.py`.

## Tests

- `python3 selftest.py --jobs 3` takes about six minutes on two cores. `python3 selftest.py test_guard` runs one file.
- Last run: 956 tests, and every one passes except **`test_gc_reaps_gone_root_and_stops_orphan`** in `test_api`. It fails the same way in the cloud workspace on the code before this work, and passes in CI.
- That failure leaves a `fake_api_server.py` holding port 8800 which ignores SIGTERM, and the next run then fails about 80 API tests. Before rerunning: `pgrep -af fake_api_server`, then `kill -9` those pids.
- `test_entry_launcher` needs a Python older than 3.11. `uv python install 3.10` puts one in `~/.local/bin`; add that folder to `PATH`.
- `test_scenario_pack_serves_logs_and_stops` in `test_ios` failed once on the old code and passed in the later runs, so it may be flaky.
- `test_plugin_freshness` fails until the version is bumped, so bump before the full run.

## Per ticket

Tick its boxes, set `**Status:** done`, bump the patch version in `.claude-plugin/plugin.json`, and commit. Ticket 16's baseline scoring is the owner's step, because it spends tokens.

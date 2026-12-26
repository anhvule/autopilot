# Gate integrity: handoff between sessions

Read this, then `spec.md`, then only the tickets in your batch. Work a small batch, commit one ticket at a time, push, and update this file.

## Where it stands

| Ticket | State |
|---|---|
| 01, 02, 18, 19 | done, one commit each |
| 03–17, 20–22 | not started |

18 and 19 came first because neither is blocked and both help the rest: a faster suite, and a core module for new code to import.

**Next batch:** 03, 04, 05. 03 and 04 needed 02, which is done.

After that: 06, 07 → 08 → 09, 10, 11, 13 → 12. Also open now, in any order: 14, 15, 16, 17, 20 (then 21, 22). Doing 20 before 08 would save migrating the Verifier's new modules later.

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

## Pointers for 03–05, from reading the code (not yet tried)

- **03**: `review_rounds.required()` treats any Lane but `full` as quick, so an empty Lane needs only `fresh`. `cmd_lane` overwrites the Lane every time. Many tests review without running `lane`, so expect to touch their setup. Investigate runs get `lane: full` from `init`.
- **04**: `start_problem()` accepts a file with no `from` as a whole-diff review, and `covered_through()` agrees. `round_count()` intersects the reviewers' heads; the spec wants the largest number of distinct commits any one required reviewer covered. `deliver()` clears the waiting keys. `apply_round_cap` only runs inside `review record`.
- **05**: `failure_signature()` replaces every digit, which is how `test_round_1` hides `test_round_2`. The disclosure check is the bare word `known-red` in `handoff_problems()`. In `flaky.observe()` the pending key contains the command text, and a changed tree drops it.

## Tests

- `python3 selftest.py --jobs 3` takes about five minutes on two cores. `python3 selftest.py test_guard` runs one file.
- Last run: every file passes except **`test_gc_reaps_gone_root_and_stops_orphan`** in `test_api`. It fails the same way in the cloud workspace on the code before this work, and passes in CI. CI was green on `98844c6`, in about six minutes.
- That failure leaves a `fake_api_server.py` holding port 8800 which ignores SIGTERM, and the next run then fails about 80 API tests. Before rerunning: `pgrep -af fake_api_server`, then `kill -9` those pids.
- `test_entry_launcher` needs a Python older than 3.11. `uv python install 3.10` puts one in `~/.local/bin`; add that folder to `PATH`.
- `test_scenario_pack_serves_logs_and_stops` in `test_ios` failed once on the old code and passed in the later runs, so it may be flaky.
- `test_plugin_freshness` fails until the version is bumped, so bump before the full run.

## Per ticket

Tick its boxes, set `**Status:** done`, bump the patch version in `.claude-plugin/plugin.json`, and commit. Ticket 16's baseline scoring is the owner's step, because it spends tokens.

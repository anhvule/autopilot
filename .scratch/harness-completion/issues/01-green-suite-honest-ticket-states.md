# 01: Green suite; honest ticket states

**What to build:** Gap analysis G1 and §7. `hub new <slug> --ask-file f "extra words"` is refused on every Python version, and a refused `new` leaves no task folder behind: every check runs before anything is created. The refusal is decided in the command itself, not through parser leftovers, so Python 3.9 and 3.12 behave the same; the dead duplicate return in `cmd_new` goes. The gap-closure tickets' status lines and checkboxes match their merged PRs. The README's `--plugin-dir` example uses a generic path, and its "deferred by design" line points at the harness-completion plan.

**Blocked by:** None (can start immediately).

**Status:** done

- [x] `hub new <slug> --ask-file f "extra words"` exits 2 for both argparse shapes: leftovers (Python 3.9 and this 3.12) and words already in `ask`. `hub.py` itself does not run on 3.9 (`tomllib`)
- [x] A refused `hub new` leaves no `tasks/<slug>/` folder (asserted in the test)
- [x] `hub new` with only `--ask-file`, or only words, behaves as today
- [x] Gap-closure tickets 01–09 read `**Status:** done` with every box ticked that their PR delivered, except 01's macOS suite box, which this environment cannot re-run
- [x] The README has no `/Users/<name>` path; its deferred line points to `docs/plans/2026-12-harness-completion.md`
- [x] Tested through the hub CLI (test point D)
- [x] `python3 selftest.py` passes on Linux with Python 3.12: 391 tests, 0 failures
- [ ] `python3 selftest.py` passes on macOS with Python 3.12

# 01: Green suite; honest ticket states

**What to build:** Gap analysis G1 and §7. `hub new <slug> --ask-file f "extra words"` is refused on every Python version, and a refused `new` leaves no task folder behind: every check runs before anything is created. The refusal is decided in the command itself, not through parser leftovers, so Python 3.9 and 3.12 behave the same; the dead duplicate return in `cmd_new` goes. The gap-closure tickets' status lines and checkboxes match their merged PRs. The README's `--plugin-dir` example uses a generic path, and its "deferred by design" line points at the harness-completion plan.

**Blocked by:** None (can start immediately).

**Status:** ready-for-agent

- [ ] `hub new <slug> --ask-file f "extra words"` exits 2 on Python 3.12 and on 3.9
- [ ] A refused `hub new` leaves no `tasks/<slug>/` folder (asserted in the test)
- [ ] `hub new` with only `--ask-file`, or only words, behaves as today
- [ ] Gap-closure tickets 01–09 read `**Status:** done` with every box ticked that their PR delivered
- [ ] The README has no `/Users/<name>` path; its deferred line points to `docs/plans/2026-12-harness-completion.md`
- [ ] Tested through the hub CLI (test point D)
- [ ] `python3 selftest.py` passes on macOS with Python 3.12

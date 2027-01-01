# 06: Past the Day ceiling Autopilot picks up nothing more by itself, and stops nothing

Status: ready-for-agent
Blocked by: 02

**What to build:** Spec decisions 6, 7 and 8, and ADR 0010, which says why it only gates what starts. Ticket 02 counts the day; this ticket acts on it.

- `[day] token_ceiling = <n>` in Autopilot's config. Without it, or with 0, there is no ceiling.
- At or over it a pass picks up no ticket by itself. A ready ticket stays where it is. It is no refusal: the first pass after the day ends takes what waited, in the order it would have had.
- **A start the owner asked for goes through and is counted:** `autopilot start <T>`, with or without `--investigate`, from the owner's terminal or from the Owner channel. The line it prints, and the notice, say that the day is over its ceiling.
- **Nothing under way is touched:** a run in flight is told nothing and keeps its own Run cap; a claim is verified; a delivered PR is watched and gets its CI turns; an answer reaches its run.
- The owner is told once a day when the ceiling is reached: the use, the ceiling, how many tickets wait, and when the day ends. Once more, as a quiet line, at 80% of it. Neither is said again that day after a restart.
- To let Autopilot pick up more today, the owner runs `autopilot extend --today <n>` from their own terminal: a ceiling for this day only, above the use so far. It is refused inside an agent session, and it is never a run's call.
- `status --json`, in the `day` of ticket 02, gains `token_ceiling`, `reached` (true or false) and `waiting`, the ids of ready tickets it holds back. `autopilot status` says it in one line.
- `autopilot check` prints the ceiling. When none is set it prints the median day and the highest of the last 14, from the scoreboard's numbers, so that the owner picks from their own history.
- `CONTEXT.md` has **Day ceiling** already; check that it still says what was built.

**Where it is today:** `autopilot/autopilot.py`, the pass that picks tickets up and its caps (`repo-cap-<r>` as a `waits_for`), `cmd_start`, `cmd_extend`, the notices, `status_json`.

**Done when**

- [ ] With a ceiling of 1M and 1.1M used: a pass picks nothing up; a run in flight goes on to its own cap; its claim is verified; its red PR gets its CI turn.
- [ ] `autopilot start` on that day starts the run, and its line says the day is over its ceiling.
- [ ] After local midnight the ticket that waited is taken.
- [ ] One notice at the ceiling and one quiet line at 80%, and none again that day after a restart.
- [ ] `extend --today` raises it for the day only and is refused in an agent session.
- [ ] A config without `[day]` behaves to the letter as before.
- [ ] The new status keys are in the full fixture and in `docs/status-for-programs.md`; the version stays 1.
- [ ] `python3 selftest.py --jobs 4` passes.

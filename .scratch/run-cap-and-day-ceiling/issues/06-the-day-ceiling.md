# 06: Past the Day ceiling Autopilot picks up nothing more by itself, and stops nothing

Status: done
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

- [x] With a ceiling of 1M and 1.1M used: a pass picks nothing up; a run in flight goes on to its own cap; its claim is verified; its red PR gets its CI turn.
- [x] `autopilot start` on that day starts the run, and its line says the day is over its ceiling.
- [x] After local midnight the ticket that waited is taken.
- [x] One notice at the ceiling and one quiet line at 80%, and none again that day after a restart.
- [x] `extend --today` raises it for the day only and is refused in an agent session.
- [x] A config without `[day]` behaves to the letter as before.
- [x] The new status keys are in the full fixture and in `docs/status-for-programs.md`; the version stays 1.
- [x] `python3 selftest.py --jobs 4` passes.

## Decided

**What waits:**

- The ceiling is looked at once in a pass, after the running tickets were counted and looked at, so a Verification of this pass is in it. A ready
  ticket is held back only after all its checks: one that fails a check is refused as ever, and one somebody already works on is adopted.
- It comes before the caps. A full repo would else make a refusal, and a notice, of a ticket that waits anyway.
- **Every request goes through.** ADR 0010 also says "a request waits". All requests come from `autopilot start`, which the ADR lets through, so none
  waits for the ceiling. One that waits for a full cap goes through when there is room.
- A lost or failed ticket after its `reset` is a pickup like any other and waits. `autopilot start` takes it at once.

**What the owner is told:**

- When a run they asked for starts over the ceiling, they get a notice. Below it a start gives none, as before.
- The notice at the ceiling leaves out how many tickets wait when the pass could not look: paused, or Jira cannot be read.
- A day that goes past 80% and 100% between two passes gets the notice only.
- **A higher ceiling is told again, once**, as a higher Run cap is: else what waits at the owner's new number would wait unsaid.
- The line at 80% is in `events.log` and in the loop's own output.

**`extend --today`:**

- It takes the Ledger's lock as `extend <T>` does, so the loop has to be stopped for it and started again. It refuses a number that is not above the
  ceiling in force too: that would raise nothing.
- It is kept in the day's record in the Ledger. The higher one of it and the config's holds for that day.
- "Inside an agent session" is what the other owner commands ask: a variable an agent sets, or a process that holds a run of one of the repos.

**A ceiling taken out and set again** (the note of ticket 02): a pass without a ceiling drops `counted`, the marks of what is in some day already. The
first pass with a ceiling then marks what every ticket has used and adds nothing, exactly as the very first one does. What was used in between is in
no day. The days counted before stay.

**The status:** `token_ceiling` is the one in force today. `waiting` is what the last pass held back. The new keys are always there when `day` is. Until a pass
has counted since the ceiling was set, `day` is left out, also after it was taken out and set again.

**`check`:** the median is of the days that used any, over all repos, as on the scoreboard. A repo whose Scorecards cannot be read is named and left out.

**Tests of earlier tickets that changed:** those of ticket 02 had a ceiling of 1, which did nothing then. It is out of reach now, and they ask the same. The exact `day`
of one has the three new keys, and the one on `check` passes over the new line.

`CONTEXT.md` says what was built and was not changed. In `skills/autopilot/SKILL.md` the lines on `day` were under the CI turns and are now with the status.

**The full suite**: 2311 tests, all passed, on macOS with 4 jobs. No test had to be run again by itself.

## Known limits

- The use is that of the last pass. Several tickets can be picked up in the pass just before the ceiling, and `extend --today` compares with a use that may have grown since.
- What was used while nothing looped counts on the day of the next pass (ticket 02). After a few days off that day can reach its ceiling at once.
- A ceiling that was taken out and set again while no pass ran in between is not seen as taken out.
- The next pass after midnight takes what waited, so up to one `interval` later. A pass that waits for the Verifier ends first.
- `check` shows the config's ceiling, and not one that `extend --today` raised. The status does.
- The scoreboard's days are the machine's, also when `[day] timezone` names another.
- Shown on fakes and temporary repos only, not on a live loop.

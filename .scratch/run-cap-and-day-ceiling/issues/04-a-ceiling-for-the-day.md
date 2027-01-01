# 04: Past the day's ceiling nothing new starts, and what runs goes on

Status: ready-for-agent
Blocked by: 01

**What to build:** Spec, "A ceiling per day". Today each run has a cap, and ten runs in a day are ten caps with nobody
asked.

- New and optional in Autopilot's config: `[budget] tokens_per_day = <n>`. Without it, or with 0, nothing changes.
- The day's use is what all runs of all repos used since the owner's local midnight, counted the way a run's `usage` is
  (input, output and cache writes). It is kept in the ledger, so a restart of the loop loses nothing, and a run that
  spans midnight counts in each day what it used in that day.
- At or over the ceiling a pass picks up no ticket. A ready ticket is left where it is, and a request from a program
  waits with `waits_for` saying `daily-ceiling`. It is no refusal: the next pass after midnight takes them, in the order
  they would have had.
- **What goes on, by the spec's fixed points:** a run in flight is not stopped, told nothing and keeps its own cap. A
  claim is verified. A delivered PR is watched, and a `--ci` turn for a red PR is still sent. An answer of the owner
  still reaches its run.
- The owner is told once a day, when the ceiling is reached: the use, the ceiling, what waits, and when the day ends.
  Also once, at 80% of it, as a quiet line.
- To let more start today, the owner runs `autopilot extend --today <n>` from their own terminal: a new ceiling for this
  day only, above the use so far. Like `extend <T>` it is never a run's call and is refused inside an agent session.
- `status --json` gains an optional top-level `budget`: `tokens_per_day`, `used`, `resets_at`, and `reached` as true or
  false. `autopilot status` and `autopilot check` print the same in one line.
- A run whose tokens cannot be counted adds nothing, and the line says how many runs that is: the ceiling is then a
  floor of what was used, not a promise.

**Where it is today:** `autopilot/autopilot.py`, the pass that picks tickets up and its caps (`repo-cap-<r>` as a
`waits_for`), `count_usage`, the ledger, `cmd_extend`, `status_json`.

**Done when**

- [ ] With a ceiling of 1M and 1.1M used, a pass picks nothing up, a request waits for `daily-ceiling`, a run in flight
      goes on to its own cap, its claim is verified and its red PR gets its `--ci` turn.
- [ ] After local midnight the waiting ticket and the request are taken, in order.
- [ ] The owner gets one notice at the ceiling and one quiet line at 80%, and none again that day after a restart.
- [ ] `extend --today` raises it for the day only and is refused in an agent session.
- [ ] A config without `[budget]` behaves to the letter as before: the fixtures of the status are unchanged but for the
      new optional key in the full one.
- [ ] `python3 selftest.py --jobs 4` passes.

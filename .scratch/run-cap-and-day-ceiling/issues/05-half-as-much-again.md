# 05: At a Run cap the owner can give the run half as much again, once

Status: ready-for-agent
Blocked by: 03

**What to build:** Spec decision 5. At a Run cap the only tap today is "Clear the wait", after which the run goes on past that cap for good. With a tighter cap there are more stops, and each is all or nothing.

- A new Owner token verb, `raise`: it raises this run's token cap to one and a half times the cap it was stopped at, and ends that wait. It is accepted once per run, and only while the run waits at a token cap. Like every owner verb it needs the owner's token and is refused from a run.
- The raised cap is kept in the Ledger as `extend` keeps one, so a restart loses nothing, and the run is stopped again at the new number. A cap for the repo that is higher, or 0, wins as today.
- `status --json`: a ticket that waits at a token cap and has not been raised yet shows a second thing a tap can do. The `question` that is there today ("Clear the wait") stays as it is, for a reader that knows only that one. New and optional beside it: `questions`, a list with both, each with `mark`, `label`, `verb` and `means`. After the raise was used, the list has the one entry again, and `happened` names `autopilot extend <T> --tokens <n>` as the way to a number of the owner's own.
- `autopilot answer <T> --question <mark> --via <name>` takes the mark of either entry.
- At an hours cap nothing changes: there is only "Clear the wait".
- From a terminal it is `harness owner-token <T> raise` and then `harness owner <T> raise`.
- `means` of the new entry says the numbers: the cap it was stopped at, the new one, and that it works once.

**Where it is today:** `skills/build/scripts/owner_token.py` and the owner verbs in `harness.py`; `autopilot/autopilot.py` `stop_at_cap`, `cmd_extend`, `cmd_answer`, `status_json` and how `question` is built; `standing.py` for `happened`.

**Done when**

- [ ] A run stopped at 1,000k is raised to 1,500k by the new entry, goes on, is warned at 70% of the new cap when ticket 04 is in, and is stopped again at 1,500k with one entry only.
- [ ] A second `raise` is refused with a sentence that names `autopilot extend`.
- [ ] A reader that reads only `question` sees exactly what it saw before, and its tap still clears the wait.
- [ ] `raise` from a run, or at an hours cap, is refused.
- [ ] The new status keys are in the full fixture and in `docs/status-for-programs.md`; the version stays 1.
- [ ] `python3 selftest.py --jobs 4` passes.

# 05: At a Run cap the owner can give the run half as much again, once

Status: done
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

- [x] A run stopped at 1,000k is raised to 1,500k by the new entry, goes on, is warned at 70% of the new cap when ticket 04 is in, and is stopped again at 1,500k with one entry only.
- [x] A second `raise` is refused with a sentence that names `autopilot extend`.
- [x] A reader that reads only `question` sees exactly what it saw before, and its tap still clears the wait.
- [x] `raise` from a run, or at an hours cap, is refused.
- [x] The new status keys are in the full fixture and in `docs/status-for-programs.md`; the version stays 1.
- [x] `python3 selftest.py --jobs 4` passes.

## Decided

**Where the raise is kept:**

- The raised cap is first written to the signed store of the Verifier (`_raises/<T>.json` beside the Waivers), before the wait ends. A loop holds
  the Ledger's lock, so neither the verb nor `autopilot answer` can write there. `harness state <T> --json` has it as `raised`, and the next pass
  puts it in the Ledger's `extended`, as `extend` does. `extend` itself looks for it too, so it never takes a lower number for a raise.
- It is not in the run's own state, where a run could write it. The store says which run it was for, by when that run started. So "once per run"
  holds over a restart and a lost Ledger, and a new run of the same ticket has its own.
- It belongs to the run. An `autopilot reset` after which the same run goes on neither takes it back nor allows a second.

**When it is offered:**

- At a token cap `questions` is always there, with one entry or two. At any other wait, an hours cap too, it is left out.
- Two cases more than the ticket names have the one entry, because the tap would do nothing for the owner, and `raise` is refused there with the reason:
  the run has already used one and a half times the cap (a pass would stop it again at once), and the owner has already raised the cap with
  `extend`. `happened` says which, and the first names `extend`.
- Both entries answer the same wait, so one answer makes the other too late. Their marks differ, and the one of "Clear the wait" is as it was.
- When both caps are reached at once the wait is about the tokens, and a raise ends it for both, as "Clear the wait" does.

**Smaller things:**

- The owner's words are optional, as for `clear`. The journal of the run has the two numbers, and the words.
- It is no owner event in the Scorecard, as `clear` is none.
- Tower keeps its one button. The ticket asks for the status and the terminal only.
- `cap.from` is `extended` after a raise.

**The full suite**: 2290 tests, all passed, on macOS with 4 jobs. No test had to be run again by itself.

## Changed after the review (2027-01-01, 0.7.118)

The store said which run a raise was for by when that run started, which is a line of the run's own state file. A run that
rewrote it was offered a second raise. Worse, one that rewrote it before the next pass lost the raised cap and went on past
the old one for good, as after "Clear the wait".

- The raise is now the ticket's, whatever the run's state says: `raised_cap` no longer compares `started`. The record still
  has `run`, for a reader, and one written by 0.7.116 reads as before.
- A later run of the ticket has its own because Autopilot removes the record when it claims the ticket for a run that
  starts new (`new_run`, beside the contract it signs there). A claim that goes on from a run folder, after a restart or
  a `reset`, removes nothing. Only a run under Autopilot's claim is ever capped, so no other run needs one.
- A restart or a lost Ledger still loses nothing: the record is in the Verifier's store, and the next pass reads it.

## Known limits

- The new numbers are seen in `cap` after the next pass, as the run is told to go on then.
- When the owner sets a higher cap for the repo while the run waits, the entry still names one and a half times the old one. The repo's wins.
- As with `extend`: a run with a computed cap that was raised, and that escalates to full, keeps the raised number also when the one of full is higher.
- A record left by a run of 0.7.116 or 0.7.117 whose ticket was claimed again before 0.7.118 would be read as the new run's.
  The verb was one day old at the change, so none is known. `rm` of the file under `_raises/` in the Verifier's store ends it.

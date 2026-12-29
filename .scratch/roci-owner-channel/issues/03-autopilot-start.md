# 03: `autopilot start`

**What to build:** `autopilot.py start <T>` asks Autopilot to pick up one ticket on its next pass, and says at once when it will not. See ADR 0008.

- `autopilot run` holds the lock for as long as it loops, so `start` cannot write the ledger. It leaves a request in Autopilot's own folder, and the pass takes it.
- The command reads the ticket from Linear and runs the same checks as a pickup. Not the owner's, no ready marker, edited last by somebody else, no repo named, closed or blocked by another ticket: it prints that reason, exits non-zero and leaves no request.
- The pass checks again before it starts anything. **A request skips no check, the Owner's edit included.**
- A repo or global cap that is full is no refusal: the request waits, and `status --json` shows that it does.
- A ticket Autopilot already has gets its current status as the answer, exit 0, and no second run.
- A running loop sees a request within seconds. It does not sleep out its `interval` first.
- When no loop is running, the command says so. The request stays for the next one.
- `run --dry-run` names a waiting request and leaves it.
- A run has no business starting other runs, so the guard refuses the command in a run's session.

**Blocked by:** 01 (`status --json` shows a waiting request).

**Status:** done

- [x] A ready ticket that was asked for is picked up by the next pass, once
- [x] Each failed check prints its reason, exits non-zero and leaves no request
- [x] A ticket edited by somebody else between the request and the pass is not started, and `status --json` says why
- [x] A full cap keeps the request, and the ticket starts when there is room
- [x] Asking twice, or for a ticket already running, starts nothing more
- [x] A looping `run` takes a request in under 10 seconds with an `interval` of 300
- [x] A request that cannot be read does not stop the pass
- [x] Linear out of reach is reported, and leaves no request
- [x] The guard refuses the command in a run's session
- [x] `skills/autopilot/SKILL.md` describes it; `python3 selftest.py` passes; plugin version bumped

## Decided

- **One set of checks:** `Pass.ready` in `autopilot/autopilot.py`. The pass and `start` both ask it. It gives the reason, the repo and the notes, with the blockers last, because the pass adopts work that is there already before it looks at blockers, as before.
- **Three states no pass ever saw.** The query of the pass leaves out tickets in `triage` or `duplicate`, and archived ones. `start` reads one ticket by its id, so it does get those. The shared checks now refuse them: `state-is-<type>`, `ticket-archived`.
- **`Linear.issue` had only the title and the description.** It stays as it is for `autopilot ticket`. `Linear.candidate` reads one ticket with the same fields as `candidates`, from one list in the code, the description's history on later pages included.
- **The pass reads a requested ticket by itself** when its own query does not list it. That query gives at most 50 tickets, and none that was closed or given to somebody else since. So a request always gets an answer.
- **A request** is the file `requests/<T>` in Autopilot's home. The name is the request, and in it is only the time. One whose content cannot be read still counts, because it goes through every check anyway. A file with another name, or a folder, is no request.
- **What was asked for goes first**, oldest first, before other ready tickets. Otherwise those could take the free slot each time.
- **A request ends** when its ticket is in the Ledger, on `reset` or `adopt`, or when a check fails. The Ledger then has only that reason, and the owner is told, also when an older try was refused for the same. One asked for again while the pass worked on it stays, and the loop takes it within seconds. A request whose file cannot be removed is told once for each reason (`answered` in the Ledger), and `status --json` shows it as refused, not as waiting.
- **`start` ends no earlier request** (review). When the ticket fails a check now, the earlier request stays, and the printed line says so. The next pass refuses it, so whoever made it finds the reason in `status --json`. When `start` dropped it, the ticket was nowhere.
- **`status --json`** has `requests` only when one waits, with `asked_at` and `waits_for`. A ticket is in one of `tickets`, `requests` and `refusals`, never in two. `version` stays 1.
- **Exit codes**, in line with `answer`: 0 asked for, or the Autopilot has it; 1 not asked for, with the reason; 2 a wrong command line, as with no plain ticket id.
- **The loop** looks at the folder every 3 seconds. It makes a pass only for a request the last pass did not see. A ticket that pass left waiting, for a cap, Linear or the end of a pause, wakes it no more, however often it is asked for (review). `start` then says that the next pass looks again.
- **Is a loop running?** A looping `run` writes its pid and start time to `loop` in Autopilot's home, and takes that away at its end. `start` reads it and never touches the lock. A killed loop leaves the file, and the start time shows that it is old.
- **The guard** refuses `start` where it refuses `answer`: in every session in a harness repo, not only in a run's. There is no session check in the command itself: see the known limits.

## Shown by

- `Start` in `autopilot/selftest.py`. One test has a real loop in a second process with `interval = 300`. The checks are tried on the shape Linear returns too, where a field that is not asked for is missing.
- `OwnerVerbs` in `tests/test_gate_guard.py`, and `HarnessRepos` in `tests/test_fast_path.py`.
- Each safety was taken out once in a copy, and a test failed for it.

## Known limits

- `start` itself does not check whether a run calls it, as `answer` does. The guard covers that, and every check still holds for a request made by hand.
- The new query has not run on live Linear. Its fields and state types were checked against Linear's public schema. That Linear answers an unknown id with "Entity not found" is from memory: with another text, `start` says that Linear cannot be read, and a request for a deleted ticket waits. Only `status --json` shows that, as `linear-cannot-be-read`: the owner gets no notice.
- A ticket that waits because Linear could not be read, or because of a pause that is over, waits out the `interval`.
- When a ticket fails a check and `requests` cannot be read either, `start` names only the folder. It still exits 1 and starts nothing (second review).
- No test asks again for a ticket whose refused request is still there, and then looks at `status --json`. The reviewer tried it by hand, and it was right.
- "Within seconds" holds while the loop sleeps. A pass that runs the Verifier ends first, and that can take long.
- An Autopilot that has been looping since before this version knows no requests, and `start` says that nothing loops. Start it again.
- A request makes a pass come early. What a pass decides by "the next pass", such as believing a green PR with fewer checks, then comes sooner too.
- `start` and a pass can fetch the same repo at the same moment. If git refuses one of them, that one gives the fetch error as its reason. Ask again.

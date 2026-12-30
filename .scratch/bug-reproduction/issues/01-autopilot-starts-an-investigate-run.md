# 01: Autopilot starts an investigate run from evidence and reports its result

**What to build:** Spec slice 1, user stories 1 to 4.

**Blocked by:** None

**Status:** done

- [x] `autopilot start <T> --investigate --evidence <dir>` starts the run; the Owner's edit and every other start check still apply
- [x] The evidence is in `inputs.md` and `evidence/` verbatim
- [x] `status --json` shows the gate, the Verdict and the result file's path as new optional keys; the interface version is unchanged, and a ticket that is not an investigate run has the same answer as before
- [x] `autopilot answer` with go, redirect or stop settles the Diagnosis gate
- [x] A stop at the gate ends the run as delivered with its Verdict and no PR
- [x] `--investigate --unattended` is still refused
- [x] `python3 selftest.py` is green

## Decided

- **Where the evidence goes.** `start` copies the folder at once to `evidence/<T>/<time>/` in Autopilot's home, because the caller's folder may be gone when a pass starts the run. The typed command is `/harness:build <T> --investigate --evidence <that copy>`, and `harness init` (which got the same flag) copies it into the run. Autopilot still writes into no run folder.
- **`inputs.md` and `evidence/`.** Every file is in `evidence/`, byte for byte, subfolders included. `inputs.md` names each one and has the whole text of each `.md` file: that is what somebody wrote. A log or a crash event is only named there, as when the owner pastes one.
- **The ticket's own text** goes in as `<T>.md`, because the run has nothing else that says it. It is not signed as the Approved contract: the Diagnosis writes this run's contract. Evidence that has a `<T>.md` of its own is refused.
- **Refused as evidence:** no folder, an empty one, a link, and a file named like a secret (`core.is_secret`, with the repo's patterns).
- **Once an investigation, still one.** While the copy is there, a pass picks the ticket up as an investigation, also when it was refused first and became ready later. Otherwise the loop would give an Incident to an unattended build. The `reset` of a failed or lost ticket keeps it. A `reset` in any other state ends it.
- **The result file** is `task/<T>/result.json`. Only the harness writes it, and the guard refuses a hand edit: at `harness wait <T> owner "diagnosis"`, after the owner's answer, and after `prove --reproduction`. `suspect` is the Cause with its citations, and the Culprit when one is named. `tried` and `notes` come from two optional sections of the Diagnosis, `## Tried` and `## Notes`. `control` is always `not-run` until ticket 02.
- **`status --json`**, `version` still 1: `gate`, `gate_mark` and `result` are new, and `verdict` is there from the gate on. A redirect takes `result` and `verdict` away until the next gate, because that Diagnosis was sent back.
- **No `question` at the gate.** A reader shows a button for a `question`, and no one tap answers a gate. So the mark has a key of its own, and a Roci that does not know it shows what it shows today.
- **The answer** is `autopilot answer <T> --question <gate_mark> --via <name> --gate go|redirect|stop [--words "<theirs>"]`. A redirect needs the words, because the run works from them. The mark is for the wait and the exact Diagnosis and contract, so a change to either makes the answer too late. A go is refused as before without a clean cold read. An answer takes back an unused go, redirect or stop from the terminal.
- **A stop** is delivered with its Verdict on the next pass, `fix` included. On another Verdict the run is told once to write its handoff. A run the owner started by hand shows as before. An ordinary run that claims a Verdict still stays blocked.
- **Attended through another program.** Every command typed to such a run has `--investigate` in place of `--unattended`. `references/investigate.md` says to open no dialog then.

## What differs

- `harness owner <T> go|redirect|stop` has a `--diagnosis <mark>` flag, only for `autopilot answer`. A test says that these verbs take no `--question`, so that name was not used.
- Autopilot now drives, and caps, an investigation it started. Until now each one was adopted.

## Shown by

- `Investigate` in `autopilot/selftest.py`: a real repo and the real harness, with a fake terminal and tracker.
- `HandedOver` and `ResultFile` in `tests/test_investigate.py`, and one more spelling in `OwnerVerbs` in `tests/test_gate_guard.py`.
- They were committed first and failed on the missing behaviour.
- Each safety was taken out once in a copy, 19 in all, and a test failed for each.
- The full suite: 1912 tests, OK, on macOS. Version 0.7.95.

## Known limits

- **A ready ticket may start as an ordinary build first.** The loop picks up any ticket with the Ready marker by itself. When it does so before `start --investigate` is called, `start` exits 1 and says so. A marker in the ticket that says "investigate" would close this. That is a product decision, so it was not made here.
- **The `## Repo reality` table is still asked for**, because the ticket says that every start check applies. Whoever writes the bug ticket has to give one.
- `reproduction` is `not-verified` at every gate: `prove --reproduction` works only after a go.
- What needs the owner's own words is still answered from their terminal: which ref is deployed, and a base other than the one the Diagnosis proposes. The same goes for a run cap before the gate is answered, for which Roci and Tower have no button (roci-owner-channel 06).
- Nothing checks that the Cause, Tried or Notes in the result file paste no probe output. The run is told not to.
- A delivered investigation keeps its window and worktree until the owner runs `/harness:build-cleanup <T>`. After that `result` is gone from the status, and `verdict` stays.
- When the ticket already has a run folder of an investigation that the Autopilot does not know, the pass adopts that one and the new evidence is not used.
- No live run was made: no real agent, Jira or Roci. The Roci side is work in the home.

# 05: What a run learnt about the app is kept, on the owner's approval

**What to build:** Spec slice 5, user story 12.

**Blocked by:** 01

**Status:** done

- [x] A run reads `.harness/app-notes.md` first when it exists
- [x] Additions are proposed at the gate and written only with an Owner token
- [x] A declined proposal changes nothing
- [x] `python3 selftest.py` is green

## Decided

- **The proposal is `## Notes` of the Diagnosis.** Ticket 01 already puts that section into `result.json` as `notes`, so the gate shows it to whoever reads the result file, Roci included. The result file did not change, and the run writes no second file.
- **A verb of its own, `app-notes`.** The owner types `harness owner-token <T> app-notes "<their words>"`, and then `harness owner <T> app-notes` adds the notes. It is apart from go, redirect and stop, so the owner can stop a run and still keep what it learnt, or say go and keep nothing.
- **The token is for the notes the owner saw.** It holds a hash of the section, and the owner's terminal prints the lines it will add, with control characters spelled out. When the notes change, the token no longer works and a new one is needed.
- **Only notes that a gate has shown.** A token is refused when `result.json` does not hold these notes: before the first gate, after a change without a new gate, and after a redirect, which takes the result file away. The same goes for using one. A token made before a redirect works again at the next gate, within its 15 minutes, when the notes are the same.
- **Declined is no token.** There is no command to decline. Nothing is written, nothing is recorded, and nobody is asked again.
- **Where they go.** The main checkout's `.harness/app-notes.md`. The notes are added after what is there, under a comment line with the run and the time. A new file starts with `# App notes`. Notes the file already has are refused, and so are notes that paste probe output, as in a PR body.
- **Git does not see the file.** It is in the core's exclude list, which `init` writes to `.git/info/exclude`, like the simulator pin.
- **Read first.** `harness init` prints `APP_NOTES=<path>` when the file exists, for a new run and one that goes on, ordinary or investigate. The build skill (route step 1) and `references/investigate.md` say to read it before anything else.
- **The guard.** While a run is at work it refuses an Edit, a Write, a shell write and a delete of that file, and `harness owner <T> app-notes` when no token waits. With no run at work the file is the owner's to edit.

## What differs

- The spec says the run proposes a diff. What the owner is shown is the lines to add, because the file only grows at its end. A run cannot propose to change or remove a line: the owner edits the file for that.
- `## Notes` of a Diagnosis now has one meaning. Ticket 01 left it as an optional section with none.
- Version 0.7.96.

## Shown by

- `tests/test_app_notes.py`, 23 tests on a real repo and the real harness: `ReadFirst`, `Proposed` and `Declined`, one class for each of the first three boxes.
- 20 of them were committed first. 18 failed on the missing behaviour, and two passed, because they say what already held: `init` prints nothing when there is no file, and the gate shows the notes.
- Three were written after the code: a path the guard cannot read, no run at work, and a redirect after the token.
- Each safety was taken out once in a copy, 18 in all, and a test failed for each.
- The full suite, `python3 selftest.py --jobs 4`, on macOS: 1935 tests, and 1934 passed. The one that failed, `test_api.LocalDbMigrations.test_already_running_skips_migrate`, starts a server, and other workers ran the same suite on the same ports (bead ap-a48). It passed by itself, and then the whole of `test_api` passed by itself, 167 tests.

## Known limits

- **No answer through Roci.** `autopilot answer` cannot keep notes. Roci can show `notes` from the result file and the line to type. A flag for it would grow the interface with Roci, so the owner decides.
- **Only an investigate run can propose notes**, because only it has a Diagnosis. An ordinary run that learnt something has no way yet.
- **Nothing checks that the run opened the file.** `init` names it and the skill says to read it first. No live run was made.
- Nothing looks for a secret in the notes, beyond pasted probe output. The owner reads the lines in their own terminal before the token exists.
- Fenced blocks and HTML comments under `## Notes` are left out, as they are in `result.json`, so what is kept is what was shown.
- After `/harness:build-cleanup <T>` the run folder is archived, and its notes can no longer be kept.
- The notes are kept in the order they were approved. The owner tidies the file by hand, and nothing limits its size.
- The backup of a Team repo takes the file along, as it takes every file of `.harness/` but the simulator pin. That was read in `bootstrap.snapshot_sources` and not tested here.
- A file of that name in a run's own worktree is not guarded. Nothing reads it.
- `references/run-files.md` and the plan-reviewer do not say what `## Notes` is for: neither may be edited (WORKER.md). `references/investigate.md` says it.

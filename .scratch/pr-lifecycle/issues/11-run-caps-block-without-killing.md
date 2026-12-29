# 11: Run caps block a run without killing it

**What to build:** One stuck Unattended run can no longer burn the owner's quota or a whole night. Each repo can set a token cap and an hours cap per run. On each pass Autopilot reads a running run's usage so far (tokens from the existing transcript counter, time since dispatch). At either cap it sends the run an owner wait with reason `run cap: tokens` or `run cap: hours`, moves the ticket to blocked and notifies once. It never closes the terminal, so the worktree, run folder and context survive. Adopted runs are counted but never capped. See roadmap capability F and spec stories 61–62, 65–67, 69–70.

**Blocked by:** None (can start immediately, once the trigger fires)

**Status:** done

**Trigger:** did not fire. The owner lifted the hold on tickets 08 to 12 on 2026-12-29 without it, so there is no run to record. It was to be one run whose Scorecard shows more than 2× the median tokens per run in its repo.

**Decided by the owner, 2026-12-29:**

- At a cap the run is told to stop. It is marked as waiting on the owner, one message is typed into its window, and the owner is notified once. No tool is blocked, no hook changes, no window is closed and no interrupt is sent.
- The hours cap counts only time not spent waiting on the owner. The text above says "time since dispatch".

**Settled by the overseer's brief, 2026-12-29:**

- `token_cap` and `hours_cap` under `[repos.<name>]`. A value that is no positive number is named by `check`, and `run` does not start.
- Tokens are input, output and cache_write from `learn.transcript_tokens`. cache_read is left out. "unknown" never reaches a cap.
- The wait goes through `harness wait <T> owner "run cap: …"`. Autopilot writes no file in a run folder.
- Both caps at once are one notice, tokens first. A run that waits already is looked at when it goes on. An adopted run is counted and never capped.
- The owner's answer lets the run go on past that cap, and the other one still holds.

**What the Ledger keeps on a ticket, for 12:**

- `usage`: `tokens` (the last count that was known), `seconds` (seen working) and `seen` (the last pass that saw it working; gone while the clock stands still). Only in a repo with a cap.
- `capped`: the value of each cap the run was stopped at, as in `{"tokens": 2000000}`. A cap fires only when it is higher than that, so a raised cap holds again by itself.
- `run_cap`: the reason on the board, only while the ticket is blocked for it.

`run_caps(cfg, rec)` is the only place that says which caps a run has. It gets the ticket's record, so `extend` can keep a number there, and computed defaults can come in there too. `cap_problems` checks the config.

**Choices the brief left open:**

- The usage call returns only the tokens. The dispatch time is on the Ledger already (`claimed_at`), and the hours come from the passes.
- Of the time between two passes at most two intervals count. That covers Autopilot being off, a sleeping laptop, and a pass that waited for a Verifier. It undercounts rather than caps a run wrongly.
- The cap is checked before the run is told to go on, so a run answered on another question, or sent back by the Verifier, is not started and stopped again. It gets that message after the owner's answer to the cap.
- Both caps reached at once are recorded as `run cap: tokens`. The notice names both, and one answer covers both.
- After an answer to a cap, `--answered` is typed into a busy window too. The message to stop may still be queued there, and the run would obey it after the answer and never go on.
- When the harness refuses the wait, the run is still told to stop, and the ticket stays running. Blocked without a wait would read as answered on the next pass. Tower sends nothing for a running ticket, so that notice is a macOS one only.
- The state is read again just before the wait is recorded, so that a question the run asked meanwhile is not overwritten.
- A run whose window is dead or gone is not capped: nothing runs there.
- `status` has a `usage` column when a ticket has a count, and is as before otherwise.
- `watch_pr` saves the Ledger only when the failing checks changed (from 08's review). Each pass still saves once at its end.

**Checked:**

- One count reads every transcript of the repo: 0.21 s for 93 MB, 0.13 s for 35 MB, on this machine's real transcripts. So there is no cache, and one count per pass and run.
- The counter finds a run by a typed `/harness:build <T>`: it did for both real sessions with such a ticket here.
- Tower needed no change. Its button for this wait is "Clear the wait". `harness wait <T> clear` without an Owner token is refused, as for any owner wait.

**Known limits:**

- Told to stop is not stopped: a run that ignores the message goes on, and is not told again. A busy one reads it only when its current step lets it.
- The counter counts a whole session that names the run's build command, also one the owner used for other things in that repo.
- A crash between the recorded wait and the saved Ledger leaves the ticket blocked with the right reason, but nothing is typed into the window, and after the answer the same cap stops the run once more.
- `reset` forgets the hours and the answer. The tokens are counted from the transcripts, so a run over its token cap is stopped once more after it.
- After a wait the harness refused, that cap is not tried again for this run.
- When `run --once` runs less often than every two `interval`s, the hours are undercounted, and a cap may never be reached.
- A cap set while a run is under way counts its hours from then on.
- When a repo's passes often wait for a long Verifier, the hours are undercounted by that wait.
- Tested on fakes, and the wait, the token and the count on a real harness run in a throwaway repo. Not yet on a live run.

- [x] Per-repo config accepts a token cap and an hours cap; with neither set, nothing changes
- [ ] Autopilot's dependency interface gains a run-usage call returning tokens so far and dispatch time (tokens only, see above)
- [x] Reaching the token cap sends the owner wait, blocks the ticket and notifies once
- [x] Reaching the hours cap does the same with its own reason
- [x] The terminal is never closed or sent an interrupt
- [x] An adopted run over a cap is not paused
- [x] "Run cap" is added to CONTEXT.md
- [x] Autopilot selftests cover both caps, the adopted run and no-config; `python3 selftest.py` passes; plugin version bumped

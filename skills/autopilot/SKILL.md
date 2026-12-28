---
name: autopilot
description: Start, pause and read the Autopilot, the loop that turns tickets with an Owner's edit into draft PRs. Usage — /harness:autopilot start | status | pause | resume | check | ticket
disable-model-invocation: true
argument-hint: start | status | pause | resume | check | ticket
---

# Autopilot

`autopilot` below means `python3 "<plugin root>/autopilot/autopilot.py"`. Config and state live in `~/.harness/autopilot/`.

- **check**: `autopilot check`. Run it first. It exits non-zero until `config.toml` has the owner's Linear user id and at least one `[repos.<name>]` with a path, and the paths are git checkouts.
- **One ticket**: `autopilot ticket <ID> --contract <file>` reads that Linear issue and writes a contract file. Pass the file to `harness init --contract`. A fence or backticks wrapping the whole title or description is removed. A description that already has headings is kept; otherwise it becomes `## Goal`.
- **start**: `autopilot run --dry-run` first and show the owner what it would pick up. Then `autopilot run` in its own terminal tab (`--once` for a single pass). Never start it inside a run or any other agent session: the Verifier refuses there.
- **status**: `autopilot status` prints the board (ticket · repo · AI · status). Report it as is.
- **Claims**: when a run's `done` exits 0, the next pass runs `harness verify <T>` and waits for it. The ticket is delivered only when that Verification passes for the PR's current head; a later push is verified again. The Verifier starts its own reviewers, so each claim uses tokens. A failure the run can fix goes back to it: the Autopilot types `/harness:build <T> --unattended --returned` into its window, and the ticket is running again. At round 3 it waits on the owner instead. Any other failure, such as a reviewer that crashed, shows as blocked with the reason, once per claim and head. The owner can run `harness verify <T>` again from their own terminal, and the next pass reads the result. Only the owner can dismiss a finding that is wrong, from their own terminal: `harness owner-token <T> dismiss <id> --note "<why>"`, then `harness verify <T> --dismiss <id>`. A PR the owner has already merged is not verified. An adopted run is not verified for them.
- **Contracts**: picking a ticket up (since 0.7.56) approves its text for the Verifier, which reads removed tests and breaking changes from that copy. After a later edit to the ticket, the owner runs `autopilot ticket <ID> --contract <file>` and then `harness approve-contract <ID> --file <file>` from their own terminal.
- **Answers from Tower**: a tap ends the wait, and the next pass tells an idle run to go on with `/harness:build <T> --unattended --answered`. A run you answer in its own window is not told twice.
- **Team repos**: the Verifier uses the config the owner approved, never the main checkout's file. With none approved, every claim shows as blocked and names the command. The owner runs `harness approve-config` in that repo from their own terminal, then `harness verify <T>` for each blocked ticket. After a later config change they approve again.
- **pause / resume**: create or delete `~/.harness/autopilot/PAUSE`. Paused, it still watches and cleans up, but picks up nothing new.
- **After a crash**: a ticket left at claimed is settled on the next pass. With no window and no run started, or a window nothing was typed into (it is closed), the ticket is released and goes through the ready checks again. When the build command may have been typed, the Autopilot waits 10 minutes for the run folder. Then it shows the ticket as blocked, leaves the window alone and names the command to type.
- **A stuck ticket**: `autopilot adopt <T>` leaves it to the owner. `autopilot reset <T>` forgets it, so the next pass may pick it up again. Failed and lost tickets wait for that `reset`. A lost run then goes on from its run folder, with the contract it started with. A failed ticket's window is closed first if it is idle and was never used for the run. A ticket somebody else is working on is adopted instead. Both commands are the owner's call, never yours.

The Autopilot never writes into a run folder and never decides a product question. Blocked runs reach the owner as a macOS notification.

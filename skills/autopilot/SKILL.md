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
- **start**: `autopilot run --dry-run` first and show the owner what it would pick up. Then `autopilot run` in its own terminal tab (`--once` for a single pass). Never start it inside a run.
- **status**: `autopilot status` prints the board (ticket · repo · AI · status). Report it as is.
- **pause / resume**: create or delete `~/.harness/autopilot/PAUSE`. Paused, it still watches and cleans up, but picks up nothing new.
- **A stuck ticket**: `autopilot adopt <T>` leaves it to the owner. `autopilot reset <T>` forgets it, so it may be picked up again. Both are the owner's call, never yours.

**PR watch.** On each pass, a delivered draft is checked for red CI and merge conflicts. Either moves the ticket to blocked and notifies once per state change; green again returns it to delivered. Cleanup still waits for MERGED. The Autopilot never marks ready or merges.

The Autopilot never writes into a run folder and never decides a product question. Blocked runs reach the owner as a macOS notification.

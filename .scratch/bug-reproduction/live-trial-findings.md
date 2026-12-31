# Live trial 1 of the bug investigation: findings

2026-12-31, attended, on the owner's Mac. One Spendly incident ("the app closes itself", 1.1.0 against 1.0.0), asked for in Roci.
Rule since this trial: nothing new is built until one bug has gone through live; each row is fixed and then seen working live.

| # | What happened | Evidence | State |
|---|---|---|---|
| 1 | No `autopilot run` was looping, so the request for the ticket sat there. The owner's only signal was one quiet notice in Roci. | `status --json` listed the ticket under `requests`; no ledger or event log existed | The owner starts the loop in a session of its own. Roci should say plainly when a ticket waits because nothing loops: open |
| 2 | The agent's window was never seen as ready: Claude Code started in auto mode, and its footer "auto mode on" is none of the phrases `terminal.py` knows. Nothing was sent to the window. | The window's screen; `events.log`: "released ...: Autopilot stopped after claiming it, nothing was sent to its window" | Fixed by this change; not yet seen working live |
| 3 | The agent's window opened on the owner's default model, not the one the owner wants for workers. | The window's banner | Config: `[ai.claude] cmd` names the model. Set on the owner's Mac; not a change of this repo |
| 4 | The incident asked for a reproduction with Instruments. Roci's diagnosis did not carry that sentence, so the evidence given to Autopilot does not have it. | Roci's `evidence/attachments.md` has it, `diagnosis.md` has not | Open, Roci's side |

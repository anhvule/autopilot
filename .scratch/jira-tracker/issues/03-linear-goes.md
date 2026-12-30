# 03: Linear goes

**What to build:** no part of the harness asks for a Linear key or names Linear as a place tickets come from.

- `tracker.Linear` and Autopilot's `Linear` class go, with their tests.
- Tower's Linear queries: Tower does not run where Roci is the Owner channel (ADR 0008). Its Linear part is taken out or left behind a clear "not available" message, whichever is smaller; its other selftests still pass. Say in the ticket's answer which was done.
- `skills/build/scripts/trigger.py`, `harness clarify … --source linear`, and the guard's rule on remote tools: each either moves to Jira or keeps the old word as an accepted value for old run folders. A run folder written before this change must still load.
- Docs: `README.md`, `CONTEXT.md` ("Owner's edit", "Request", "Tower"), the skills and references name Jira. Old dated notes under `docs/` and `.scratch/` stay as they are.

**Blocked by:** 02.

**Status:** ready-for-agent

- [ ] A search for "linear" outside dated notes, `.scratch/` and accepted old values finds nothing
- [ ] No command asks for `LINEAR_API_KEY` or the Linear Keychain entry
- [ ] A run folder and a ledger from before the change still load and finish
- [ ] Tower's remaining selftests pass, and the answer says what happened to its Linear part
- [ ] `python3 selftest.py` passes; plugin version bumped

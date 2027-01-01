# 03: Linear goes

**What to build:** no part of the harness asks for a Linear key or names Linear as a place tickets come from.

- `tracker.Linear` and Autopilot's `Linear` class go, with their tests.
- Tower's Linear queries: Tower does not run where Roci is the Owner channel (ADR 0008). Its Linear part is taken out or left behind a clear "not available" message, whichever is smaller; its other selftests still pass. Say in the ticket's answer which was done.
- `skills/build/scripts/trigger.py`, `harness clarify … --source linear`, and the guard's rule on remote tools: each either moves to Jira or keeps the old word as an accepted value for old run folders. A run folder written before this change must still load.
- Docs: `README.md`, `CONTEXT.md` ("Owner's edit", "Request", "Tower"), the skills and references name Jira. Old dated notes under `docs/` and `.scratch/` stay as they are.

**Blocked by:** 02.

**Status:** ready-for-human (built; one line in `run-files.md` is left for the owner)

- [ ] A search for "linear" outside dated notes, `.scratch/` and accepted old values finds nothing (open: one line in `skills/build/references/run-files.md` is left for the owner, see below)
- [x] No command asks for `LINEAR_API_KEY` or the Linear Keychain entry
- [x] A run folder and a ledger from before the change still load and finish
- [x] Tower's remaining selftests pass, and the answer says what happened to its Linear part
- [x] `python3 selftest.py` passes; plugin version bumped (0.7.92)

## What was decided

- **Tower's Linear part is taken out,** not left behind a message. That was the smaller of the two: about 80 lines go and nothing takes their place. The new-work notice was the only thing it did. An old Tower config with `linear_notices`, or `TOWER_LINEAR_OWNER` in the environment, still runs, and the setting does nothing. Whether such notices come back for Jira is still tower-m3-m4 05.
- **`tracker.Linear` and Autopilot's `Linear` are gone.** `autopilot ticket` reads Jira only. Without a `[jira]` table it says which setting is missing.
- **`harness clarify … --source`** takes `session`, `jira` and `telegram`. `linear` is still taken, for old run folders and because `run-files.md` still names it.
- **The guard's rule on remote tools** now covers Jira and Atlassian servers. Before this, a run could write to Jira through one. Those servers name their tools in the style of `getJiraIssue`, so a name that starts with a reading word in that style counts as a read. Linear stays in the rule: its server may still be connected, and taking it out would let a run write there.
- **`trigger.py`** only had the word in its help. Nothing it does changed.
- **A Ledger ticket without `tracker: jira`** is still an old Linear one (ticket 02). It runs to `cleaned`, and Jira is never asked about it.
- `tests/fixtures/linear/` is `tests/fixtures/tickets/` now. The files were never in Linear's own shape, but for one, which is a plain ticket now.
- The tests of the Linear client went with it. The same cases are tested on Jira in `tests/test_jira.py` and in Autopilot's selftest: long histories, who edited last, an unknown ticket, a refused login. The texts in `test_ticket_intake.py` are checked as before, on a stand-in tracker.

## Left for the owner

- `skills/build/references/run-files.md`, line 180: `--source session|linear|telegram` should say `session|jira|telegram`. Editing that file makes the Reviewer scores out of date, so it is best done together with the next scoring. Until then the line still works as written.
- The Keychain entry `harness-linear` is not read any more. Nothing here deletes it.

## Where the word still is

- Old values and their tests: `harness.py` (`--source`), `autopilot.py` (the Ledger comment), `guard_rules.py`, and tests that hold an old record or call a Linear tool.
- Dated notes: `docs/2026-*`, `docs/plans/`, ADR 0008, `agent-harness-blueprint.md` (the old source design) and `.superpowers/`.

## Known limits

- The names of the Atlassian tools are from memory. They were checked against Atlassian's published list on 2026-12-30: ticket 05 has what passed and what did not. A tool that writes but is named like `findAndReplace`, with a reading word first, passes the guard now. Before this, such a name was refused on a Slack or Linear server.
- On live Jira only the login, the search and two refusals were tried (ticket 04, 2026-12-30).

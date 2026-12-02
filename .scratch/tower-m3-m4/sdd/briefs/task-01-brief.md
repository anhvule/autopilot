# 01: Tower Slack check-once ingest

**What to build:** On Tower’s cadence, mentions plus configured channels are pulled once each, Haiku sorts them into “my work” or silent, nothing is kept as an inbox, and survivors go through the existing Tower rules → real-state check → shadow/send path.

**Blocked by:** None (can start immediately).

**Status:** claimed

- [ ] Mentions and configured channels are the only Slack surfaces watched
- [ ] Haiku sorts each event into “my work” or silent before any send path
- [ ] Each event is checked once and kept nowhere (no Slack inbox)
- [ ] Surviving events flow through Tower rules, still-true checks, and shadow/send
- [ ] Selftest covers sort, dedupe, and “kept nowhere” on fakes
- [ ] `python3 selftest.py` passes

## Plan context (binding)

From `docs/plans/2026-11-autopilot-and-tower.md`:
- Q17: Slack is pulled every 15 minutes and sorted by Haiku: mentions plus the configured channels only, each event checked once and kept nowhere.
- M3: Slack pulled every 15 minutes, Haiku sorting into "my work" or silent. Only mentions and configured channels are watched.
- State lives in `~/.harness/tower/` ($HARNESS_HOME): config.toml · rules.toml · seen.log · shadow.log
- Tower reads Autopilot ledger read-only, sends nothing outward (until later tickets), starts nothing.
- Every survivor: Tower rules → check against real state → send or drop → remember in seen.log.
- Vocabulary: CONTEXT.md (Tower, Tower rule, Autopilot, Ledger, Owner’s edit, Ready marker, Hub, Clarify file, Needs you, Handoff).

## Work location

Worktree: `/Users/jackle/Documents/autopilot/.worktrees/01-tower-slack-check-once-ingest`
Branch: `ticket/01-tower-slack-check-once-ingest`

Note: there is already uncommitted WIP in `tower/tower.py` and `tower/selftest.py` implementing Slack pull/sort/cadence. Finish it under TDD, ensure tests pass, commit.

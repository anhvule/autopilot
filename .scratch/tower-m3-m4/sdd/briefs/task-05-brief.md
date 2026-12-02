# 05: Tower shadow week, then live Telegram sends

**What to build:** After a week of shadow logging what would have been sent, compare cost against the write-up numbers, then turn shadow off for real Telegram sends. Config and docs match live mode; selftest stays green.

**Blocked by:** 01 (Slack ingest), 02 (free-text Sonnet), 03 (PR-ready enrichment), 04 (new-work).

**Status:** ready-for-agent

- [ ] Shadow mode logs what would have been sent for a full week of real traffic
- [ ] Cost is compared to the write-up (~$0.004 quiet Slack check, ~$0.05 per reply)
- [ ] Live sends can be enabled only after that review
- [ ] Config/docs reflect how to run shadow vs live
- [ ] `python3 selftest.py` passes with live path still guarded in tests

## Plan context (binding)

From `docs/plans/2026-11-autopilot-and-tower.md`:
- Done when: selftest covers rule filter, dedupe, chat-id guard. Then run a week in shadow mode, logging what it *would* have sent, before turning on real sends. Compare cost against write-up (~$0.004 per quiet Slack check, ~$0.05 per reply).
- Config: shadow.log already part of Tower state layout.
- This ticket is about enabling the live path behind config/docs + a review gate, not actually waiting a calendar week in CI.

## Work location

Create/use worktree under `/Users/jackle/Documents/autopilot/.worktrees/05-tower-shadow-week-then-live-sends` on branch `ticket/05-tower-shadow-week-then-live-sends`.

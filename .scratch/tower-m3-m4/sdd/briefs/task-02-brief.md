# 02: Tower free-text via read-only Sonnet

**What to build:** Free-text from the owner’s Telegram chat is answered by a Sonnet agent with read-only tools; a Tower guard hook refuses every write and every outbound action.

**Blocked by:** None (can start immediately).

**Status:** claimed

- [ ] Owner free-text in the configured chat produces an answer from a read-only Sonnet agent
- [ ] A Tower guard hook refuses every write and every outbound action from that agent
- [ ] Messages from any other chat id are still dropped
- [ ] Selftest proves a write attempt is refused end-to-end
- [ ] `python3 selftest.py` passes

## Plan context (binding)

From `docs/plans/2026-11-autopilot-and-tower.md`:
- Free text: a Sonnet agent with read-only tools. A `tower` guard hook refuses every write and every outbound action.
- Bot: private Telegram bot; messages from any other chat id are dropped.
- M3 writes nothing outward (Q18) until M4.

## Work location

Worktree: `/Users/jackle/Documents/autopilot/.worktrees/02-tower-free-text-readonly-sonnet`
Branch: `ticket/02-tower-free-text-readonly-sonnet`

Note: commit `17ef459` already exists on this branch. Verify acceptance criteria; only amend/add if gaps remain.

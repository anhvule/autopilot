# 06: Tower Slack reply drafts (first outward write)

**What to build:** Tower shows a drafted Slack reply with Send / Don’t send buttons. Only the owner’s tap sends it. This is the first outward write: guard hook, selftest proving nothing sends without a tap, and an ADR for breaking “Tower writes nowhere.”

**Blocked by:** 05 (Tower shadow week, then live Telegram sends).

**Status:** ready-for-agent

- [ ] A drafted Slack reply reaches the phone with Send and Don’t send buttons
- [ ] Only a Send tap posts to Slack; Don’t send drops the draft
- [ ] Guard hook + selftest prove nothing sends without a tap
- [ ] ADR records the decision to allow this first outward write
- [ ] `python3 selftest.py` passes

## Plan context (binding)

From `docs/plans/2026-11-autopilot-and-tower.md`:
- Q18: M3 writes nothing outward. Slack reply drafts wait for M4.
- M4: Tower shows a drafted reply with Send / Don't send buttons. Only your tap sends it. This is the first outward write, so it needs its own guard hook rule, a selftest proving nothing sends without a tap, and an ADR (it's hard to reverse and surprising to anyone who knows the earlier "Tower writes nowhere" rule).

## Work location

Create/use worktree under `/Users/jackle/Documents/autopilot/.worktrees/06-tower-slack-reply-drafts` on branch `ticket/06-tower-slack-reply-drafts`.

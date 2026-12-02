# 03: Tower PR-ready notice carries handoff verdict

**What to build:** When the Ledger hits delivered, the PR-ready phone message includes title, handoff verdict, and link — not bare status text.

**Blocked by:** None (can start immediately).

**Status:** claimed

- [ ] A delivered Ledger ticket produces a PR-ready notice with title, handoff verdict, and link
- [ ] Missing handoff fields degrade gracefully without inventing a verdict
- [ ] Selftest covers the enriched message shape on fakes
- [ ] `python3 selftest.py` passes

## Plan context (binding)

From `docs/plans/2026-11-autopilot-and-tower.md`:
- Messages: PR ready (title, verdict from the handoff, link)
- Vocabulary: Handoff

## Work location

Worktree: `/Users/jackle/Documents/autopilot/.worktrees/03-tower-pr-ready-handoff-verdict`
Branch: `ticket/03-tower-pr-ready-handoff-verdict`

Note: commit `1adcc21` already exists on this branch. Verify acceptance criteria; only amend/add if gaps remain.

# 05: Tower shadow week, then live Telegram sends

**What to build:** After a week of shadow logging what would have been sent, compare cost against the write-up numbers, then turn shadow off for real Telegram sends. Config and docs match live mode; selftest stays green.

**Blocked by:** 01 (Slack ingest), 02 (free-text Sonnet), 03 (PR-ready enrichment), 04 (new-work).

**Status:** needs-triage (on hold since 2026-12-29: Roci owns Telegram)

- [ ] Shadow mode logs what would have been sent for a full week of real traffic
- [ ] Cost is compared to the write-up (~$0.004 quiet Slack check, ~$0.05 per reply)
- [x] Live sends can be enabled only after that review
- [x] Config/docs reflect how to run shadow vs live
- [x] `python3 selftest.py` passes with live path still guarded in tests

## Comments

**2026-12-29:** Opened again. On the owner's Mac `~/.harness/` held only a `backups` folder: no Tower config, no `shadow.log`, no `cost.log`. So no week of real traffic was logged and no cost was compared. The code, the gate (`shadow = false` needs `live_reviewed = true`) and the docs are merged and stay. The week starts with Live trial 1 ([live-proving 05](../../live-proving/issues/05-live-trial-1.md)). The cost review and the switch to live sends stay here, outside that plan. Ticket 06 (Slack reply drafts) is merged but has never sent anything, because it needs live mode.

**2026-12-29, later the same day:** On hold. Roci is the owner channel and uses the only bot, so Tower does not run ([ADR 0008](../../../docs/adr/0008-roci-is-the-owner-channel.md)). The shadow week no longer starts with Live trial 1. What is left to decide after that trial: whether Tower's Slack and Linear notices, its reply drafts and the Hub's clarify questions move to Roci, or are dropped.

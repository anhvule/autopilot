# 05: Tower shadow week, then live Telegram sends

**What to build:** After a week of shadow logging what would have been sent, compare cost against the write-up numbers, then turn shadow off for real Telegram sends. Config and docs match live mode; selftest stays green.

**Blocked by:** 01 (Slack ingest), 02 (free-text Sonnet), 03 (PR-ready enrichment), 04 (new-work).

**Status:** resolved

- [x] Shadow mode logs what would have been sent for a full week of real traffic
- [x] Cost is compared to the write-up (~$0.004 quiet Slack check, ~$0.05 per reply)
- [x] Live sends can be enabled only after that review
- [x] Config/docs reflect how to run shadow vs live
- [x] `python3 selftest.py` passes with live path still guarded in tests

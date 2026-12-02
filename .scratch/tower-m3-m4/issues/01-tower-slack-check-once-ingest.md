# 01: Tower Slack check-once ingest

**What to build:** On Tower’s cadence, mentions plus configured channels are pulled once each, Haiku sorts them into “my work” or silent, nothing is kept as an inbox, and survivors go through the existing Tower rules → real-state check → shadow/send path.

**Blocked by:** None (can start immediately).

**Status:** resolved

- [x] Mentions and configured channels are the only Slack surfaces watched
- [x] Haiku sorts each event into “my work” or silent before any send path
- [x] Each event is checked once and kept nowhere (no Slack inbox)
- [x] Surviving events flow through Tower rules, still-true checks, and shadow/send
- [x] Selftest covers sort, dedupe, and “kept nowhere” on fakes
- [x] `python3 selftest.py` passes

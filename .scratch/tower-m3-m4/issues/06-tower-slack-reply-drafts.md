# 06: Tower Slack reply drafts (first outward write)

**What to build:** Tower shows a drafted Slack reply with Send / Don’t send buttons. Only the owner’s tap sends it. This is the first outward write: guard hook, selftest proving nothing sends without a tap, and an ADR for breaking “Tower writes nowhere.”

**Blocked by:** 05 (Tower shadow week, then live Telegram sends).

**Status:** resolved

- [x] A drafted Slack reply reaches the phone with Send and Don’t send buttons
- [x] Only a Send tap posts to Slack; Don’t send drops the draft
- [x] Guard hook + selftest prove nothing sends without a tap
- [x] ADR records the decision to allow this first outward write
- [x] `python3 selftest.py` passes

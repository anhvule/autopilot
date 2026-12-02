# 02: Tower free-text via read-only Sonnet

**What to build:** Free-text from the owner’s Telegram chat is answered by a Sonnet agent with read-only tools; a Tower guard hook refuses every write and every outbound action.

**Blocked by:** None (can start immediately).

**Status:** resolved

- [x] Owner free-text in the configured chat produces an answer from a read-only Sonnet agent
- [x] A Tower guard hook refuses every write and every outbound action from that agent
- [x] Messages from any other chat id are still dropped
- [x] Selftest proves a write attempt is refused end-to-end
- [x] `python3 selftest.py` passes

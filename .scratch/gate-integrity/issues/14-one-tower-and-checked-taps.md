# 14: One tower and checked taps

**What to build:** One Send tap posts once. A second Tower refuses to start, a tap is accepted only from the owner as sender, and Tower remembers its place in the update stream across restarts. Stories 41–42.

**Blocked by:** None (can start immediately)

**Status:** done

**Decided by the owner, 2026-12-27:**

- Taps count only in a private chat, where `chat_id` is also the owner's user id. There is no separate owner setting. In a group, notices still go out and taps do nothing.
- When Tower crashed in the middle of a Send, it asks after the restart, with Send again and Drop, and posts nothing until a tap.
- Every other tap made while Tower was off counts after the restart. A Send tap does not: Tower asks for it again.

- [x] A second `tower run` exits 2 while the first holds the lock
- [x] A tap from a sender who is not the owner, in the owner's chat, does nothing
- [x] The update offset is saved and reused after a restart; an old Send tap is not replayed
- [x] A Send tap whose draft was already posted posts nothing
- [x] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

# 14: One tower and checked taps

**What to build:** One Send tap posts once. A second Tower refuses to start, a tap is accepted only from the owner as sender, and Tower remembers its place in the update stream across restarts. Stories 41–42.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] A second `tower run` exits 2 while the first holds the lock
- [ ] A tap from a sender who is not the owner, in the owner's chat, does nothing
- [ ] The update offset is saved and reused after a restart; an old Send tap is not replayed
- [ ] A Send tap whose draft was already posted posts nothing
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

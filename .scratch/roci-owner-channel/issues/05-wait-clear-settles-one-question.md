# 05: `harness wait <T> clear` settles only the question its token is for

**What to build:** `harness wait <T> clear` reads the open question, uses the Owner token and then writes the state. A question the run asks between that read and that write is cleared too, though the owner never saw it. The verb must check the question again when it writes, or do both under one lock that `harness wait <T> owner` takes too.

Found in the review of [02](02-autopilot-answer.md). The window was about a tenth of a second there (median 73 ms, on a throwaway repo). It is older than 02, and is the same for a tap in Tower, `autopilot answer` and `harness owner-token`. 02 closed the part before the token is made.

**Blocked by:** 02.

**Status:** ready-for-agent

- [ ] A question asked between the read and the write stays open, and the command says that it came too late
- [ ] `autopilot answer` then exits 3, and Tower says "already answered or no longer open"
- [ ] The token used for it is spent, and applies to nothing else
- [ ] `owner <T> another-round` is checked for the same gap, and closed or shown not to have it
- [ ] An ordinary answer works as before; `python3 selftest.py` passes; plugin version bumped

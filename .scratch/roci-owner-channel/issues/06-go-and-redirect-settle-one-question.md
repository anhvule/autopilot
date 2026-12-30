# 06: `go` and `redirect` end only the wait they answer

**What to build:** `harness owner <T> go` and `redirect` answer the diagnosis gate, but they clear whatever the run waits on when they are applied. A question the run asked after the owner's token was made is cleared unseen, and so is a run cap, so that a run past its cap goes on. The answer to the gate must stand, and every other question must stay open.

Found while building [05](05-wait-clear-settles-one-question.md), where the table under "The other verbs" has it. It is wider than the gap 05 closed: from the moment the token is made, up to 15 minutes, not a tenth of a second. A Retry cap and a round cap stay open already.

**Blocked by:** 05.

**Status:** ready-for-agent

- [ ] A question asked after the token was made stays open with all its fields, and the answer to the gate is applied
- [ ] A run cap stays open whenever it was set: only `wait clear`, or "Clear the wait" in Roci or Tower, lets a run go on past it
- [ ] The command says what the run still waits on, and the run does not go on as if nothing were open
- [ ] The gate's own wait ends as before, also when the run records it just after the token was made
- [ ] `stop` is looked at again, and changed or left with the reason
- [ ] An ordinary `go` and `redirect` work as before; `python3 selftest.py` passes; plugin version bumped

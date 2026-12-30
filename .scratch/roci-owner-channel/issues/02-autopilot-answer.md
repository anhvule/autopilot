# 02: `autopilot answer`

**What to build:** `autopilot.py answer <T> --question <mark> --via <name>` gives the owner's answer to the question `status --json` showed. It mints an Owner token and applies its verb at once. See ADR 0008.

- It is what `handle_answer_tap` in `tower/tower.py` does today. Move that to one shared place and let Tower call it too.
- The mark must match what the run asks now. An answer to an old, answered or changed question exits non-zero and changes nothing.
- The verb is not an argument: the open question decides it. Today that is one more Review round, or ending the wait.
- `--via` is recorded as who made the token, as Tower records `tower`.
- When the verb is refused after the token was made, the token is spent, as in Tower.
- It does not write the ledger, so it works while `autopilot run` holds the lock. The next pass sees that the run goes on.
- The guard (`skills/build/scripts/gate_guard.py`) refuses this command in a run's session, however the script is named or reached, as it refuses `owner-token`. It stops a fallible run and is not the security boundary (ADR 0007).

**Blocked by:** 01 (`status --json` gives the mark).

**Status:** ready-for-agent

- [ ] A matching answer ends an owner wait, and one allows another Review round
- [ ] A second answer with the same mark exits non-zero and changes nothing
- [ ] An answer with an old mark exits non-zero after the run has asked something newer
- [ ] A ticket the ledger does not know, or one that waits for the owner's words, is refused with the reason
- [ ] A refused verb leaves no usable token behind
- [ ] The guard refuses the command in a run's session, with a test for each way of writing it that the `owner-token` tests cover
- [ ] The "Clear the wait" hints that name only Tower also name this way
- [ ] "Owner token" in CONTEXT.md names this source too
- [ ] Tower's selftests pass; `python3 selftest.py` passes; plugin version bumped

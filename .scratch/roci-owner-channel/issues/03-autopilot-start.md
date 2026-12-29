# 03: `autopilot start`

**What to build:** `autopilot.py start <T>` asks Autopilot to pick up one ticket on its next pass, and says at once when it will not. See ADR 0008.

- `autopilot run` holds the lock for as long as it loops, so `start` cannot write the ledger. It leaves a request in Autopilot's own folder, and the pass takes it.
- The command reads the ticket from Linear and runs the same checks as a pickup. Not the owner's, no ready marker, edited last by somebody else, no repo named, closed or blocked by another ticket: it prints that reason, exits non-zero and leaves no request.
- The pass checks again before it starts anything. **A request skips no check, the Owner's edit included.**
- A repo or global cap that is full is no refusal: the request waits, and `status --json` shows that it does.
- A ticket Autopilot already has gets its current status as the answer, exit 0, and no second run.
- A running loop sees a request within seconds. It does not sleep out its `interval` first.
- When no loop is running, the command says so. The request stays for the next one.
- `run --dry-run` names a waiting request and leaves it.
- A run has no business starting other runs, so the guard refuses the command in a run's session.

**Blocked by:** 01 (`status --json` shows a waiting request).

**Status:** ready-for-agent

- [ ] A ready ticket that was asked for is picked up by the next pass, once
- [ ] Each failed check prints its reason, exits non-zero and leaves no request
- [ ] A ticket edited by somebody else between the request and the pass is not started, and `status --json` says why
- [ ] A full cap keeps the request, and the ticket starts when there is room
- [ ] Asking twice, or for a ticket already running, starts nothing more
- [ ] A looping `run` takes a request in under 10 seconds with an `interval` of 300
- [ ] A request that cannot be read does not stop the pass
- [ ] Linear out of reach is reported, and leaves no request
- [ ] The guard refuses the command in a run's session
- [ ] `skills/autopilot/SKILL.md` describes it; `python3 selftest.py` passes; plugin version bumped

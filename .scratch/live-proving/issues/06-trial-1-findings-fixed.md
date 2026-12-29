# 06: Live trial 1's findings are fixed

**What to build:** The same rule as JAC-6 (plan Q16). Each P1 or P2 row in `live-run-findings.md` from Live trial 1 becomes a ticket in this folder, numbered from the first free number at or above 10 (ticket 01 may have used some), naming the rows it closes. Each is one run and one PR, with a checker and a selftest where a checker can judge the behaviour. P3 rows go to the plan's Parked list. A finding about one of the target repos, not the harness, is an owner action.

A finding that is an Escape with layer `review` opens reviewer prompt work, with ticket 02's scores as the figure before (plan Q21). Nothing else does.

When the tickets are merged, harness-completion 13 is closed and its plan's M3–M11 rows are updated.

**Blocked by:** 05 (Live trial 1).

**Status:** needs-triage

- [ ] Every row from Live trial 1 maps to a ticket here, the Parked list or an owner action
- [ ] Every P1 and P2 ticket is merged
- [ ] harness-completion 13 is `done`, with every box ticked or its reason written
- [ ] `python3 selftest.py` passes on `main`, in CI and on macOS

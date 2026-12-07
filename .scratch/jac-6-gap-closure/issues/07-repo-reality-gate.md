# 07: Repo-reality gate before the ready marker

**What to build:** Gap G12 (plan Q12). Size M. JAC-6's contract described types and screens the repo did not have (expense entries, a transaction list, currency formatting). The run found out at its first blocking question, and scope grew about 3×. The cold reader and the MISSING-means-a-ticket rule exist, but only inside the hub spec flow (`spec.py:203-208`). The ready marker is accepted at `trigger.py:53-55` with no check.

1. A ticket contract carries a `## Repo reality` table. Each row maps an assumed type, screen or module to a `file:line` at base, or to `MISSING — prerequisite: <ticket id>`.
2. A deterministic checker (shared code, no model) reads the table. Each `file:line` must exist at the target repo's base. Each MISSING row must name a prerequisite ticket. A contract with no table fails.
3. `trigger.py` runs the checker before accepting the ready marker. Autopilot refuses the ticket, posts the reason the way it already does for other refusals, and does not claim it.
4. `harness init` runs the same checker. An attended run stops before planning, unless the owner passes `--no-reality-check`, which the journal records.
5. `hub reality <repo> <contract>` runs the existing cold reader against the target repo and writes the table into the contract for the owner to review. The checker never calls a model.

**Blocked by:** None.

**Status:** done

Shipped in anhvule/autopilot#60 (0.7.6); this label was closed out later. The trigger and `harness init` share one git-only checker, `--no-reality-check` is journaled and refused when unattended, and `hub reality` writes the table.

- [x] A contract with no `## Repo reality` table is refused by the trigger and by `harness init`
- [x] A row whose `file:line` is missing at base is refused, and the message names the row
- [x] A MISSING row with no prerequisite is refused; with one, it passes
- [x] `harness init --no-reality-check` proceeds and journals the override
- [x] `hub reality` with a fake cold reader writes the table into the contract
- [x] `skills/hub/references/spec.md` and the harness-init or build skill describe the table and the command
- [x] **Repo reality** is in CONTEXT.md
- [x] `python3 selftest.py` passes — close-out run on `main`, macOS Python 3.12: 715 run, 2 failed (`test_ios.OtpTyping` killed-status, `test_plugin_freshness` main-worktree path), both known on `main`.

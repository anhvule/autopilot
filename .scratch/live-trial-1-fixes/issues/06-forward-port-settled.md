# 06: The Forward-port is settled by a choice, with no empty pull request

**What to build:** Spec decision 6; row 13. Every investigating Hotfix owes a second pull request. When the cherry-pick conflicts because `main` never had the code, the only way on was an empty commit by hand and an empty pull request.

- When the port conflicts, or none of the changed files exist on the base, the owner chooses: "nothing to port" or "bring it to the base". The wait names both, and `status --json` shows them as choices.
- "Nothing to port" is the owner's decision: an Owner token or the Owner channel records it, with their words. No commit by hand, no second pull request. The Hotfix's pull request body and the handoff say it, and the Forward-port reproductions are recorded as not applicable to the base with the reason.
- `done`, the Verifier and `cleanup` treat a recorded choice as a settled Forward-port.
- "Bring it to the base" keeps today's path.
- Glossary: "a Hotfix is not delivered until its Forward-port is settled: a second pull request, or the owner's recorded choice that there is nothing to port." Add a dated paragraph to ADR 0006 with the same.

**Where it is today:** `skills/build/scripts/forward_port.py` `owed`, `cmd_forward_port`, `_wait`, `reproduction_problems`, `never_on_main`, `done_problems`, `disclosure_problems`, `cleanup_problems`; the `done` gate in `skills/build/scripts/harness.py`; `skills/build/references/investigate.md`.

**Blocked by:** None

**Status:** ready-for-agent

- [ ] A conflict asks the choice; the choice needs the owner and is journaled with their words
- [ ] After "nothing to port": no second pull request, `done` passes, the body says so, cleanup does not wait for a pull request
- [ ] After "bring it": as before
- [ ] A run cannot record the choice itself
- [ ] Glossary and ADR 0006 changed
- [ ] `python3 selftest.py` is green
- [ ] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2

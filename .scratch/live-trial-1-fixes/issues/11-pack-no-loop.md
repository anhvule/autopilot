# 11: The pack: Roci says plainly when no loop runs

**What to build:** Row 1, approved by the owner before the trial. The pack is the home's `packs/harness` (not in this repo; the home has a local git repository). A ticket asked for while no `autopilot run` is looping sits there, and the owner's only sign is one quiet line.

- When the status says no loop runs and a ticket of a goal waits for one, the owner gets a message that is not quiet: what waits, that no loop runs, and the command that starts one. Once per goal, and again only after a loop ran and stopped.
- When a loop starts, the goal says so quietly and goes on.

**Where it is today:** `hooks.py` (the quiet "waits at Autopilot" line); `adapters/autopilot.py`.

**Blocked by:** 09

**Status:** ready-for-agent

- [ ] A scenario test: a request with no loop tells the owner once; a loop that starts ends it
- [ ] The pack's suite passes
- [ ] `python3 selftest.py` is green
- [ ] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2

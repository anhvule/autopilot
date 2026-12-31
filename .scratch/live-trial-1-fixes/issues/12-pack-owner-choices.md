# 12: The pack: the forward-port choice and a blocking question as cards

**What to build:** Spec decisions 5 and 6. The pack is the home's `packs/harness` (not in this repo; the home has a local git repository). Tickets 05 and 06 put two kinds of owner choice into `status --json`; this ticket shows them.

- The Forward-port choice is a card with two buttons, "Nothing to port" and "Bring it to main", each with one line of what follows. The tap goes back through `autopilot answer` with the owner's words.
- A blocking question is a card with its choices, the owner's earlier answer first and marked with where it was said, and free text where the question allows it.
- A tap that carries no choice is never offered for these.

**Where it is today:** `hooks.py` `_ask`, `_asked`; `adapters/autopilot.py`.

**Blocked by:** 05, 06

**Status:** ready-for-agent

- [ ] Scenario tests for both cards, each button
- [ ] The answer reaches Autopilot with the choice and the words
- [ ] The pack's suite passes
- [ ] `python3 selftest.py` is green
- [ ] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2

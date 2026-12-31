# 10: The pack: a blocked ticket's card says what happened and what the tap does

**What to build:** Spec decision 9; rows 12, 25 and 28. The pack is the home's `packs/harness` (not in this repo; the home has a local git repository). Today the card's text is Autopilot's one line, the button is "Clear the wait", a wait no button can answer is a notice, and Roci's `now` then says "Nothing waits on you".

- A card shows the sentence of what happened and, per button, what the tap does, from the fields of ticket 09.
- When only a command can answer, the card is a real question with the command and one button, "I ran it, look again", which makes the pack read Autopilot's status at once. The goal shows as waiting on the owner. No change to Roci's core.
- The question closes itself when the status no longer waits.
- While a claim is being verified the goal says so, once and quietly.

**Where it is today:** `adapters/autopilot.py` `poll`, `_ticket`, `SETTLE_S`; `hooks.py` `follow`, `_ticket`, `_ask`; the workflows `autopilot-ticket`, `autopilot-fix`, `harness-build`.

**Blocked by:** 09

**Status:** ready-for-agent

- [ ] Scenario tests in the pack for: a cap, a port conflict, an unapproved config, a Verification in flight
- [ ] `now` lists the goal as waiting on the owner in the command case
- [ ] The pack's suite passes against the core on `main`
- [ ] `python3 selftest.py` is green
- [ ] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2

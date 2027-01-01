# Token budget: tighter run caps and a daily ceiling, without lowering the bar

## The problem

Autopilot caps one run at three times the median of the repo's finished runs, whatever its Lane, and has no ceiling
over all runs. That stops a runaway and nothing else: an ordinary costly run passes, a quick ticket gets the budget of
a full one, and ten tickets in a day cost ten runs with nobody asked. The first live bug used about 640,000 tokens for
a one-cause fix in a small app.

Nobody can say today where those tokens went, or whether a cheaper run would have been a worse one. A Scorecard has one
total, and the scoreboard shows output tokens per version.

## What must not change

The bar a run has to clear stays where it is. These are fixed points, and every ticket here is tested against them:

1. **The same proofs.** `harness done` asks for the same Proofs, reviews and checks at 10% of a cap and at 99%. No
   ticket here lets a run skip a reviewer, a review round, a Proof or the Verification to stay under a number.
2. **The Verifier and the PR watch are not in the budget's way.** A claim that is made is verified, and a delivered PR
   is watched, also when the day's ceiling is reached: they use no model or little, and leaving work unverified costs
   more than it saves.
3. **A running run is not cut off by the ceiling.** The ceiling decides what starts. A run in flight ends at its own
   cap, or when it is done: work stopped halfway is tokens with nothing to show.
4. **Reviewer models are not part of this.** The agents' models stay as they are. A cheaper reviewer is a question for
   `harness eval`, with its saved scores, not for a budget.
5. **The owner decides past a limit.** At a cap or the ceiling Autopilot waits and says so once. It never raises a
   limit itself, and a run never can.

## Decided

- **Measure first.** Ticket 01 lands before any limit moves, so that every later number is read from Scorecards.
- **Cost is read beside quality.** The scoreboard shows, per Lane, the tokens of a run next to whether its claim was
  verified the first time, its review findings and its escapes. A cap is tight enough when runs that end under it are
  verified the first time as often as before.
- **A cap per Lane.** The default cap of a run is computed from finished runs of its own Lane, at 2 times their median,
  once there are at least 5 of them. Until then the cap of today holds (3 times the median of all runs).
- **A warning before the stop.** At 70% of its token cap a run is told once, in its window, what it has left. It is told
  to finish the contract and start nothing optional, and that the bar is the same.
- **A ceiling per day,** over all repos, set by the owner in tokens. No default: without the key nothing changes. The
  day is the owner's local day.
- **Everything only grows.** New config keys are optional, `status --json` gains optional keys and stays version 1, and
  each new key gets its line in `docs/status-for-programs.md` and its place in `tests/fixtures/status-json-full.json`.

## Not part of this

A ceiling in money, a monthly ceiling, a cheaper model for the quick Lane, and a memory of the repo between runs. Each
may save more, and each needs the numbers of ticket 01 first.

## Tickets

1. `01-where-the-tokens-went.md`: the Scorecard and the scoreboard say where tokens went, beside quality.
2. `02-a-cap-for-each-lane.md`: the default cap is computed per Lane, and tighter.
3. `03-a-warning-before-the-cap.md`: a run is told at 70%, and the bar is tested to be the same.
4. `04-a-ceiling-for-the-day.md`: nothing new starts past the day's ceiling.
5. `05-roci-shows-the-budget.md`: built in the Roci repo; the owner sees the ceiling on a card.

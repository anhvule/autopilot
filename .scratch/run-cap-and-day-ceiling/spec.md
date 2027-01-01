# Tighter Run caps and a Day ceiling, without lowering the bar

The words are those of `CONTEXT.md`: **Run cap**, **Day ceiling**, **Lane**, **Review round**, **Scorecard**. "Budget" is a word to avoid.

## The problem

Autopilot caps one run at three times the median of the repo's finished runs, whatever its Lane, and has nothing over a day. That stops a runaway and nothing else: an ordinary costly run passes, and ten tickets in a day cost ten runs with nobody asked.

Nobody can say where the tokens of a run went, or whether a cheaper run would have been a worse one. A Scorecard has one total.

What the repo `spendly` shows today, from its three Scorecards:

| Run | Lane | Tokens | Review rounds | Grade |
| --- | --- | --- | --- | --- |
| JAC-6 | full | 1,285,000 | 8 | C |
| UI-1 | quick | 803,000 | 6 | A |
| KAN-7 | full | 662,000 | 2 | A |

Review rounds drive the cost more than the Lane does: the quick run cost more than a full one. The round cap that only the owner lifts is there already and is not changed here. The Run cap of that repo is about 2.4 million, almost twice its dearest run.

## What must not change

Every ticket is tested against these:

1. **The same proofs.** `harness done` asks for the same Proofs, reviews and checks at 10% of a Run cap and at 99%. Nothing here lets a run skip a reviewer, a Review round, a Proof or the Verification to stay under a number.
2. **The Day ceiling stops nothing under way** (ADR 0010): not a run, a Verification, the PR watch or a start the owner asked for.
3. **Reviewer models are not part of this.** A cheaper reviewer is a question for `harness eval`, with its saved scores.
4. **The owner decides past a limit.** Autopilot waits and says so once. It never raises a Run cap or a Day ceiling itself, and a run never can.
5. **Nothing tightens or loosens itself.** The scoreboard says when warned or stopped runs do worse; the retro proposes; the owner decides.
6. **Everything only grows.** New config keys are optional. `status --json` gains optional keys and stays version 1; each new key gets its line in `docs/status-for-programs.md` and its place in `tests/fixtures/status-json-full.json`. A home that sets nothing new sees one change only: the computed Run cap of decision 3.

## Decided (2027-01-01, by the owner, in two rounds)

1. **The unit is tokens**, counted as today: input, output and cache writes. The Scorecard also says tokens per model, so that the unit can be looked at again with numbers.
2. **Measure first.** Ticket 01 lands before any limit moves.
3. **The computed Run cap is tighter, for every repo whose owner set none:**
   - with at least 5 finished runs of the run's own kind: 2 times their median. The kinds are the quick Lane, the full Lane, and investigations, which are a kind of their own whatever their Lane;
   - else, with at least 3 finished runs in the repo: 2 times the median of all of them;
   - else none, as today.
   A `token_cap` the owner set wins, as today.
4. **A warning at 70%** of the token cap, once, in the run's window. `warn_at` per repo changes it; 0 switches it off.
5. **At a Run cap the owner has a second button, once per run:** "Give it half as much again" raises that run's token cap by 50% and ends the wait. "Clear the wait" stays. At a second stop there is no quick raise: the card names `autopilot extend`.
6. **The Day ceiling** is the owner's number, in tokens, over all repos: `[day] token_ceiling`. No default. The day is the machine's local day; `[day] timezone` names another.
7. **What counts toward the day:** every run, whatever its repo's caps, and the Verifier's own reviews, shown apart. Tower, Roci's own workers and `harness eval` do not: Roci has its own limits, and one ceiling over both tools is later work, in Roci.
8. **The first ceiling is chosen from history:** the scoreboard shows the last 14 days, and `autopilot check` prints the median and the highest day beside a ceiling that is not set.
9. **Cost is read beside quality.** The scoreboard compares runs that were warned or stopped with runs that were not.

## Not part of this

A ceiling in money or per month, weighting tokens by model, a cheaper model for the quick Lane, fewer Review rounds, and one ceiling over Autopilot and Roci. Each needs the numbers of ticket 01 first.

## Tickets

| # | File | Waits for |
| --- | --- | --- |
| 01 | `01-where-the-tokens-went.md` | |
| 02 | `02-every-run-is-counted.md` | 01 |
| 03 | `03-a-run-cap-for-each-kind-of-run.md` | 01 |
| 04 | `04-a-warning-before-the-run-cap.md` | 03 |
| 05 | `05-half-as-much-again.md` | 03 |
| 06 | `06-the-day-ceiling.md` | 02 |
| 07 | `07-roci-shows-it.md` | 05, 06 |

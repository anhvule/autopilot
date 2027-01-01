# 04: A run is told once at 70% of its token cap, so that it finishes instead of being stopped

Status: ready-for-agent
Blocked by: 03

**What to build:** Spec decision 4. A tighter Run cap stops more runs in the middle of a change, and a run stopped there has spent its tokens for nothing. Today the first a run hears of its cap is the stop.

- When a run has used 70% of its token cap, the next pass puts one message into its window: what it has used, what is left, and in substance: finish what the contract asks, start nothing it does not ask for, do not read again what you already know, and the Proofs, the reviews and the Verification are the same as ever.
- It is said once per run and per cap. A cap that is raised later (`extend`, "half as much again", a higher `token_cap`) is warned about once more, at 70% of the new number.
- It is no wait and no notice to the owner. The run stays `running`. `status --json` shows an optional `warned` beside the ticket's `cap`, and the Ledger notes it for the Scorecard.
- When the window is gone or cannot be written to, nothing else happens: the stop at the cap still comes.
- `warn_at = 0.7` under `[repos.<name>]` is optional; 0 switches the warning off; a value of 1 or more fails `autopilot check`.

**The bar:** the message may not be read as leave to cut corners. A test holds its text to naming the Proofs, the reviews and the Verification as unchanged, and to holding none of "skip", "without review" or "good enough". The test of ticket 03, that a run near its cap is asked for the same Proofs and reviews, runs here too, after a warning.

**Where it is today:** `autopilot/autopilot.py` `count_usage`, `stop_at_cap`, and how a pass writes into a run's window for an answer or a stop.

**Done when**

- [ ] A run that passes 70% gets the message once; three more passes send nothing; at 100% it is stopped as today.
- [ ] After a raise the run is warned once more at 70% of the new cap.
- [ ] A run without a window is not blocked by the warning.
- [ ] The test of "The bar" passes; the new status key is in the full fixture and the list for programs.
- [ ] `python3 selftest.py --jobs 4` passes.

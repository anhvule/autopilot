# 03: A run is told once at 70% of its token cap, so that it finishes instead of being stopped

Status: ready-for-agent
Blocked by: 02

**What to build:** Spec, "A warning before the stop". A tighter cap stops more runs in the middle of a change, and a
run stopped there has spent its tokens for nothing. Today the first thing a run hears of its cap is the stop.

- When a run has used 70% of its token cap, the next pass puts one message into its window: what it has used, what is
  left, and these words in substance: finish what the contract asks, start nothing it does not ask for, do not read the
  repo again for what you already know, and the Proofs, the reviews and the Verification are the same as ever.
- It is said once per run and per cap. A cap that is raised later (`extend`, or a higher `token_cap`) can be warned
  about once more, at 70% of the new number.
- It is no wait and no notice to the owner: the board and `status --json` show it as an optional `warned` beside the
  ticket's `cap`. The run stays `running`.
- When the window is gone or cannot be written to, nothing else happens: the stop at the cap still comes.
- The threshold is optional config, `warn_at = 0.7` under `[repos.<name>]`; 0 switches the warning off.

**The bar:** the message may not be read as leave to cut corners. A test holds its text to naming the Proofs, the
reviews and the Verification as unchanged, and to containing none of "skip", "without review" or "good enough". The test
of ticket 02 that a run near its cap is asked for the same Proofs and reviews runs here too, after a warning.

**Where it is today:** `autopilot/autopilot.py` `count_usage`, `stop_at_cap`, and how a pass writes into a run's window
for an answer (`--answered`) or a stop.

**Done when**

- [ ] A run that passes 70% gets the message once; three more passes send nothing; at 100% it is stopped as today.
- [ ] After `extend` to a higher cap the run is warned once more at 70% of it.
- [ ] A run without a window is not blocked by the warning.
- [ ] The test of "The bar" passes; the new status key is in the full fixture and the list for programs.
- [ ] `python3 selftest.py --jobs 4` passes.

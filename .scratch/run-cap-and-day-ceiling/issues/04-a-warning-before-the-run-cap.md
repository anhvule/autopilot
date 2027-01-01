# 04: A run is told once at 70% of its token cap, so that it finishes instead of being stopped

Status: done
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

- [x] A run that passes 70% gets the message once; three more passes send nothing; at 100% it is stopped as today.
- [x] After a raise the run is warned once more at 70% of the new cap.
- [x] A run without a window is not blocked by the warning.
- [x] The test of "The bar" passes; the new status key is in the full fixture and the list for programs.
- [x] `python3 selftest.py --jobs 4` passes.

## Decided

**When it is said:**

- A pass types one message at most. A pass that sends a claim back or tells the run to go on leaves the warning to the next one.
- The run's state is read again right before the message is typed. A run that asked something or claimed done meanwhile gets nothing, so the
  warning never reads as an answer.
- It is saved in the Ledger before it is typed, as a `--ci` turn is. A crash in between costs the warning and never repeats it. When the window is gone
  the note is taken back.
- The pass prints it and writes it to `events.log`. It is no notification, and `detail` stays as it was.

**What counts as another cap:** a higher one that the owner set (`token_cap`, a cap for the kind, `extend`), or the higher one of another kind, as
after an escalation from quick to full. The ticket names only the owner's. A computed cap that is higher because a median moved is not one: the run is
not told again.

**What is kept and shown:**

- On the ticket in the Ledger, `warned`: the cap it was told of (`tokens`), whose that was (`from`) and the `kind` of run. The Scorecard
  reads it as `cap_warned`, which stays after a raise.
- `status --json` has `warned: true` beside `cap` while the run was told of the cap it has now. After a raise it is gone until the run is warned again.

**`warn_at`** is checked with the caps, so a wrong one also stops `run`. Negative numbers and what is no number fail too.

**The bar:** `tests/test_run_cap_bar.py` compares 10% with 99% as before. At 99% it now also asserts that the run was warned, once.

Three older tests in `autopilot/selftest.py` go to just below the cap before they reach it. They clear the fake window there, because the warning is
in it. What they assert of the stop is unchanged.

**The full suite**: 2272 tests, all passed, on macOS with 4 jobs. No test had to be run again by itself.

## Known limits

- It is about tokens only. Nothing is said before the hours cap.
- A run that goes from below 70% to the cap between two passes is stopped without a warning.
- tmux does not say when it could not type into a window that is there. The Ledger then says warned, as it says stopped for the message at the cap.
- A cap that gets lower after the warning is not warned about again.

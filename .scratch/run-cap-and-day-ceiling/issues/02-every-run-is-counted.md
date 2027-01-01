# 02: Every run is counted when a Day ceiling is set

Status: done
Blocked by: 01

**What to build:** Spec decision 7. Today `count_usage` counts a run only while it has a Run cap: in a repo with `token_cap = 0` and `hours_cap = 0` nothing is counted, and nothing is kept per day. The Day ceiling of ticket 06 needs both. This ticket only counts; it stops and holds back nothing.

- When `[day] token_ceiling` is set and above 0, every run's tokens are counted at each pass, whatever its repo's caps. A run in a repo without caps is still never capped.
- The Ledger keeps the use per local day: what runs used and what the Verifier's own reviews used, apart. A run that spans midnight counts in each day what it used in that day. What a pass finds after the loop was off counts in the day of that pass.
- The day is the machine's local day, or that of `[day] timezone` when it is set (an IANA name; a name that is unknown fails `autopilot check`).
- A run whose tokens cannot be counted adds nothing, and the day's record says how many such runs there were.
- Days older than 30 are dropped from the Ledger.
- Without `[day] token_ceiling` nothing changes: the Ledger gains no key, and a run without a cap is not counted, to the letter as before.
- `autopilot status` prints the day's use in one line when a ceiling is set. `status --json` gains an optional top-level `day`: `used`, `used_by_reviews`, `uncounted_runs`, `ends_at`. The ceiling's own keys come with ticket 06.

**Where it is today:** `autopilot/autopilot.py` `count_usage`, `run_tokens`, the Ledger, `status_json`; `verifier_reviews.cost` for what a Verification used.

**Done when**

- [x] With a ceiling set, a run in a repo with both caps at 0 is counted and not capped.
- [x] A run that used 300k before midnight and 200k after it gives 300k to one day and 200k to the next, also across a restart of the loop.
- [x] Without `[day]`, the Ledger and the status of every existing fixture are unchanged.
- [x] The new status keys are in the full fixture and in `docs/status-for-programs.md`; the version stays 1.
- [x] `python3 selftest.py --jobs 4` passes.

## Decided

**What the Ledger keeps** (`autopilot/day_use.py`; only once a ceiling was set): `day_use`, with

- `days`: for each local day `runs`, `reviews` and `uncounted`, the tickets whose tokens nobody could say.
- `counted`: for each ticket how much of it is in some day already. A pass adds only what is new, so a restart or a `reset`
  counts nothing twice. Both are dropped after 30 days.

**How it counts:**

- At each pass every watched ticket is counted, also one that waits, was delivered or is adopted: a run that claims done between two
  passes would else lose its last stretch. The Verifier's reviews are read after the ticket was looked at, so a Verification of
  this pass is in the day it ended.
- **Counting begins with the first pass that sees a ceiling.** What the tickets used before that is in no day. Put on that day, the
  delivered tickets of past weeks would have filled it at once, and ticket 06 would have held everything back.
- A run is `uncounted` on a day only when a session held it that day. When its tokens can be counted later that day, it is taken off.
- A run without caps now has `usage` on its ticket when a ceiling is set, so the board shows it. Nothing stops it.
- `run_tokens` also finds the sessions of a run whose folder a cleanup has archived: the cleanup used tokens too.

**The status:**

- **`day.used` is everything: the runs and the Verifier's reviews.** `used_by_reviews` is the part of the reviews. The ticket names the
  keys and does not say which; the ceiling counts both, so ticket 06 can compare `used` with it as it is.
- All four keys are there whenever `day` is, also at 0. `day` is left out until a pass has counted; the board then says so.
- A `[day]` that cannot be used (a timezone nobody knows, a ceiling that is no positive number and not 0) fails `check`, and `run` does not
  start on it, as with the Run caps. The ticket asks that only of `check` and the timezone.

**The full suite**: 2245 tests in 71 files, all passed, on macOS with 4 jobs. No test had to be run again by itself.

## Known limits

- The day changes at a pass. What is used between the last pass before midnight and the first one after it counts in the new day. That is
  one `interval`, or longer when a pass waits for the Verifier over midnight.
- An adopted run counts whole on the day it is adopted, also what it used before.
- Not counted: a ticket given to `autopilot adopt` by hand, which has no repo, one whose repo is not in `config.toml`, and a lost or
  failed one until its `reset`.
- Verifier reviews with unknown tokens add nothing and are not in `uncounted_runs`, which is about runs. The scoreboard says how many.
- A session that worked on two tickets counts for both, as in ticket 01.
- With a ceiling each pass reads the transcripts once per watched ticket, also of delivered ones: about 0.2 s for 90 MB each.
- A running loop reads `config.toml` only when it starts, so a new ceiling needs a restart of `autopilot run`.

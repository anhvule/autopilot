# 02: Every run is counted when a Day ceiling is set

Status: ready-for-agent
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

- [ ] With a ceiling set, a run in a repo with both caps at 0 is counted and not capped.
- [ ] A run that used 300k before midnight and 200k after it gives 300k to one day and 200k to the next, also across a restart of the loop.
- [ ] Without `[day]`, the Ledger and the status of every existing fixture are unchanged.
- [ ] The new status keys are in the full fixture and in `docs/status-for-programs.md`; the version stays 1.
- [ ] `python3 selftest.py --jobs 4` passes.

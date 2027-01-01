# 03: The computed Run cap is tighter, and is computed from runs of the same kind

Status: ready-for-agent
Blocked by: 01

**What to build:** Spec decision 3. Today `default_caps` gives every run of a repo 3 times the median of all its finished runs.

- The computed token cap of a run, when the owner set none:
  1. with at least 5 finished runs of its own kind that have a token count: 2 times their median. The kinds are quick, full and investigation; an investigate run is an investigation whatever its Lane;
  2. else, with at least 3 such runs in the repo: 2 times the median of all of them;
  3. else none, as today.
- Before a run's Lane is recorded it has the cap of rule 2. A run that escalates from quick to full has the cap of full from then on; what it used before counts.
- A cap the owner set wins, as today, and 0 still means none. New and optional under `[repos.<name>]`: `token_cap_quick`, `token_cap_full` and `token_cap_investigate`, each winning over `token_cap` for its kind.
- A run that was stopped at a cap keeps that number, as today: a median that moved is no higher cap of the owner's, and no lower one.
- `autopilot check` prints, per repo, the cap of each kind and what it is computed from, and says which kinds still have too few runs. `status --json` gains, on a ticket with a cap, an optional `cap`: `tokens`, `hours` and `from` (`owner`, `kind`, `repo` or `extended`).
- The Ledger notes that a run was stopped at a Run cap in a way the Scorecard can read (ticket 01 shows it).
- The hours cap is unchanged. `CONTEXT.md`, **Run cap**, says the new rule.

**The bar:** nothing in `harness done`, the reviews or the Verifier reads a cap. A test shows that a run at 99% of its cap is asked for exactly the Proofs and reviews of a run at 10%.

**Where it is today:** `autopilot/autopilot.py` `DEFAULT_TIMES`, `default_caps`, `run_caps`, `cap_lines`, `stop_at_cap`, `deps.finished_tokens`; the Scorecard's `lane` and the run's kind.

**Done when**

- [ ] With 5 quick runs of 100k and 5 full runs of 600k: a quick run is capped at 200k, a full one at 1.2M.
- [ ] With 3 runs of 662k, 803k and 1,285k and no kind at 5: every run is capped at 1,606k. With 2 runs: no computed cap.
- [ ] An investigation is capped from investigations only, once there are 5.
- [ ] A run stopped at the old cap before the update is neither stopped again at a lower one nor released by a higher one.
- [ ] `token_cap = 0` still switches the cap off for every kind.
- [ ] The new status keys are in the full fixture and in `docs/status-for-programs.md`; the version stays 1.
- [ ] The test of "The bar" passes, and `python3 selftest.py --jobs 4` passes.

# 02: The default token cap of a run is computed from runs of its own Lane, and is tighter

Status: ready-for-agent
Blocked by: 01

**What to build:** Spec, "A cap per Lane". Today `default_caps` gives every run of a repo 3 times the median of all its
finished runs. A quick ticket gets the budget of a full one.

- Once a run's Lane is recorded, its default token cap is 2 times the median of the repo's finished runs of that Lane,
  when at least 5 of them have a token count. With fewer, the cap of today holds: 3 times the median of all runs. Before
  the Lane is recorded the cap of today holds too.
- A run that escalated from quick to full gets the cap of full from then on. What it used before counts.
- A cap the owner set (`token_cap` under `[repos.<name>]`, or `extend`) wins as it does today, and 0 still means none.
  New and optional: `token_cap_quick` and `token_cap_full` under `[repos.<name>]`, each winning over `token_cap` for
  its Lane.
- A run that was already stopped at a cap keeps that number, as today: a median that moved is no higher cap.
- `autopilot check` prints, per repo, the cap of each Lane and what it is computed from, and says when a Lane still has
  too few runs. `status --json` gains, on a ticket with a cap, an optional `cap` with `tokens`, `hours` and `from`
  (`owner`, `lane`, `repo` or `extended`), beside the `usage` that is there.
- The hours cap is unchanged.

**The bar:** nothing in `harness done`, the reviews or the Verifier reads a cap. A test shows that a run at 99% of its
cap is asked for exactly the Proofs and reviews of a run at 10%.

**Where it is today:** `autopilot/autopilot.py` `DEFAULT_TIMES`, `default_caps`, `run_caps`, `cap_lines`,
`stop_at_cap`; `deps.finished_tokens`; the Scorecard's `lane`.

**Done when**

- [ ] With 5 quick runs of 100k and 5 full runs of 600k, a quick run is capped at 200k and a full one at 1.2M; with 4 of
      a Lane, that Lane's run has the cap of today.
- [ ] A run stopped at the old cap before the update is not stopped again at a lower one, and not released by a higher.
- [ ] `token_cap = 0` still switches the cap off for both Lanes.
- [ ] The new status keys are in the full fixture and in `docs/status-for-programs.md`; the version stays 1.
- [ ] The test of "The bar" passes, and `python3 selftest.py --jobs 4` passes.

# 03: The computed Run cap is tighter, and is computed from runs of the same kind

Status: done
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

- [x] With 5 quick runs of 100k and 5 full runs of 600k: a quick run is capped at 200k, a full one at 1.2M.
- [x] With 3 runs of 662k, 803k and 1,285k and no kind at 5: every run is capped at 1,606k. With 2 runs: no computed cap.
- [x] An investigation is capped from investigations only, once there are 5.
- [x] A run stopped at the old cap before the update is neither stopped again at a lower one nor released by a higher one.
- [x] `token_cap = 0` still switches the cap off for every kind.
- [x] The new status keys are in the full fixture and in `docs/status-for-programs.md`; the version stays 1.
- [x] The test of "The bar" passes, and `python3 selftest.py --jobs 4` passes.

## Decided

**Where a run's kind comes from:**

- `harness state <T> --json` has one new key, `kind`: `quick`, `full` or `investigation`, as the Scorecard has it. Without a Lane it is left
  out. Each pass keeps it on the ticket in the Ledger, as `kind`. A ticket started with evidence is an investigation before it has a run folder.
- An older Scorecard has the kind that ticket 01 reads from its state file. One whose kind is unknown counts for the repo only.

**Which cap a run has:**

- The order is: the owner's for the kind, `token_cap`, `extend`, the number it was stopped at, the computed one. `extend` can still only
  raise a cap the owner set, and 0 still wins over it.
- **A run that was stopped at a computed cap keeps that number, also when it escalates to full afterwards.** The ticket says both "has the
  cap of full from then on" and "keeps that number". The owner has let that run go on past its cap for good, and only a higher number of
  theirs (`token_cap_full`, `token_cap` or `extend`) stops it again. A run that was not stopped gets the cap of full at once.
- **The hours default is as it was: 4, once the repo has one finished run with a token count.** So a repo with one or two such runs has an
  hours cap and no computed token cap.

**What the Ledger and the status say:**

- The stop was already noted in a way the Scorecard reads: `capped` on the ticket gives `cap_stopped`. A test now holds the two together.
  New beside it is `capped_from`, whose number that was, so that `cap.from` stays true later. For a stop from before this it is `repo`.
- `cap.from` is whose number `tokens` is. Without a token cap it is whose `hours` is, and the default of 4 counts as `repo`.
- `cap` is worked out when the status is asked for, so a new config or an `extend` shows at once. The kind is the one of the last pass.
  A ticket that is adopted, lost, failed, cleaning, cleaned or ended on a Verdict has none.

**`autopilot check`** prints one line for each kind and one for a run before its Lane. One line is left when one answer holds for every run:
`token_cap` alone is set, or the repo has no finished run to go by.

**The bar** is `tests/test_run_cap_bar.py`: a real harness under a real pass, at 10% and at 99%. What `done` and `review status` say is the same to
the letter in both Lanes, and a claim gets the same reviewers from the Verifier. Ticket 04 can run it again after a warning.

Tests that held the old rule (3 times the median, from one run) hold the new one. One exact expectation, of `state --json`, has the new key.

**The full suite**: 2259 tests, all passed, on macOS with 4 jobs. No test had to be run again by itself.

## Known limits

- A run that is under way at the update and has used more than the new cap is stopped at the next pass, once.
- A cap from `extend` is the owner's number for that ticket. It stays when the run escalates, also when the cap of full is higher.
- When the owner lowers a Lane to quick, the run has the cap of quick from the next pass on, and what it used counts.
- `status --json` reads the Scorecards of each repo that has an open ticket and a cap its owner did not set.

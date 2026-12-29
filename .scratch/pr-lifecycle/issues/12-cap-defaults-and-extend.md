# 12: Cap defaults from Scorecards, and `autopilot extend`

**What to build:** Caps fit how the owner's runs actually behave, and a legitimately big run can continue with one command. When a repo has no caps set, `autopilot check` computes defaults from that repo's Scorecards (about 3× the median tokens per run; 4 hours) and shows the caps in force. `autopilot extend <T> --tokens <n> | --hours <n>` raises one ticket's cap in the Ledger; a capped run whose new cap is above its usage can be resumed by the owner. See roadmap capability F and spec stories 63–64, 68.

**Blocked by:** 11 (run caps block a run without killing it)

**Status:** done

**Trigger:** did not fire. The owner lifted the hold on tickets 08 to 12 on 2026-12-29 without it, so there is no run to record.

**Settled by the overseer's brief, 2026-12-29:**

- A repo with no `token_cap` gets 3 times the median tokens of its finished runs' Scorecards, one with no `hours_cap` gets 4 hours. Each is filled in alone. Tokens are counted as 11 counts a running run. "unknown" does not count.
- With no Scorecard to compute from there is neither default, and `check` says so.
- `0` switches a cap off, default included. 11 refused 0.
- `extend` takes the new total, not an addition, and writes only the Ledger. It does not clear the wait. The owner runs it, never a run.

**What the Ledger keeps on a ticket:** `extended`, the ticket's own caps, as in `{"tokens": 3000000}`. `run_caps` reads it and is still the only place that says which caps a run has.

**Choices the brief left open:**

- Which cap wins. For a cap the owner set for the repo: the higher of that and the ticket's own, and 0 is none. For one they did not set: the ticket's own, else the computed one.
- A computed cap moves as runs finish. Once a run was stopped at one, that value stays for the run. Otherwise a median that rose after the owner's answer would stop it a second time, and only the owner sets a higher cap.
- `extend` refuses where no such cap is in force. There is nothing to raise, and a number there would be a new limit.
- It also refuses a value equal to what the run has used, because the next pass would stop the run at once. It counts the tokens again for that: a run that was told to stop may have gone on.
- With both options, one refusal writes neither.
- "Over" is what the run's own state says (`done`), or a ticket that is failed, lost, cleaning or cleaned. A delivered run that `--fix` or `--ci` took back can be extended at once.
- A finished run is one that has claimed done, as for the retro. A Scorecard that counted 0 tokens is left out like an unknown one.
- The default of 4 hours needs a Scorecard with a token count too: one rule for both.
- When the Scorecards cannot be read, no default applies, `check` says why, and the loop goes on.
- `check` prints the cap lines before its problems or its `OK`. With a bad cap value it prints only the problems.
- `check` and `extend` need no Linear key and no tmux, so what only reads the repo moved to a class of its own, `Runs`, which `Real` extends.
- `extend` is not in the skill's argument list, like `adopt` and `reset`: the skill runs in an agent session.
- No change in `skills/build/`.

**Two assertions of 11 changed**, because the rule did: 0 is no bad value any more, and `check` prints more than `OK`.

**Known limits:**

- Nothing guards `extend` from inside an agent session. Nothing guards `adopt` or `reset` there either (tried on the guard: both pass). A run that extends its own cap still cannot clear its wait, but one that does it before the cap is reached is not stopped at the old one. The lock refuses it while `autopilot run` loops, not between two `run --once`.
- `extend` needs the Autopilot stopped, as `adopt` and `reset` do. A pass that waits for a Verifier can hold the lock for long.
- The hours `extend` compares with are those of the last pass.
- A repo with one finished run gets its caps from that one.
- `extend` on a computed cap fixes that ticket's number. It stays also when the median later rises above it.
- One Scorecard that is no valid JSON leaves the repo without defaults, because the shared reader reads all or none.
- A run that was told to stop while the harness refused the wait is not told to go on after `extend`: the owner answers in its window, as in 11.
- A ticket still at claimed after a crash loses its own cap when the next pass releases it.
- Tested on fakes, and `check` and `extend` through the real command on a real harness run in a throwaway repo, with the wait cleared by Tower's button. Not yet on a live run.

- [x] `autopilot check` prints each repo's caps in force and whether they are configured or computed
- [x] Computed defaults come from the repo's Scorecards; with no Scorecards, the check says no default can be computed and no cap applies
- [x] `extend` raises a ticket's token or hours cap in the Ledger and refuses an unknown ticket
- [x] After `extend`, the next pass does not re-block the run until the new cap is reached
- [x] `extend` refuses while another Autopilot holds the lock, like `adopt` and `reset`
- [x] The Autopilot skill describes `extend`
- [x] Autopilot selftests cover computed defaults, no Scorecards, extend and the lock; `python3 selftest.py` passes; plugin version bumped

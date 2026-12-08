# 12: Cap defaults from Scorecards, and `autopilot extend`

**What to build:** Caps fit how the owner's runs actually behave, and a legitimately big run can continue with one command. When a repo has no caps set, `autopilot check` computes defaults from that repo's Scorecards (about 3× the median tokens per run; 4 hours) and shows the caps in force. `autopilot extend <T> --tokens <n> | --hours <n>` raises one ticket's cap in the Ledger; a capped run whose new cap is above its usage can be resumed by the owner. See roadmap capability F and spec stories 63–64, 68.

**Blocked by:** 11 (run caps block a run without killing it)

**Status:** waiting-on-trigger

**Trigger:** the same as 11.

- [ ] `autopilot check` prints each repo's caps in force and whether they are configured or computed
- [ ] Computed defaults come from the repo's Scorecards; with no Scorecards, the check says no default can be computed and no cap applies
- [ ] `extend` raises a ticket's token or hours cap in the Ledger and refuses an unknown ticket
- [ ] After `extend`, the next pass does not re-block the run until the new cap is reached
- [ ] `extend` refuses while another Autopilot holds the lock, like `adopt` and `reset`
- [ ] The Autopilot skill describes `extend`
- [ ] Autopilot selftests cover computed defaults, no Scorecards, extend and the lock; `python3 selftest.py` passes; plugin version bumped

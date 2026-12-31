# 03: A Solo repo whose config is not committed is refused early

**What to build:** Spec decision 4; rows 18 and 19. The glossary says a Solo repo commits its harness files and needs no Approved config. Nothing checks it: the trial's repo said `policy = "solo"` with `.harness/` untracked, every early warning stayed silent, and the Verifier refused the claim after two hours of run.

- `bootstrap`, `doctor`, `harness init` and `autopilot check` say plainly when a repo is Solo and its config is not on the base branch, and when it is a Team repo with no Approved config. Each names the way out: commit the files, or `harness approve-config`.
- A run does not start in such a repo: `init` refuses, and Autopilot refuses the ticket with that reason, so the owner hears it at the start and on the card.
- `approval.warning()` no longer returns nothing just because the policy says Solo.
- The Verifier's own refusal stays as the last line of defence, unchanged.

**Where it is today:** `skills/build/scripts/approval.py` `warning`, `missing`; `skills/build/scripts/bootstrap.py` (policy, the UNAPPROVED line, doctor's WARN); `skills/build/scripts/harness.py` `cmd_init`; `autopilot/autopilot.py` `check`; the Verifier's refusal in `skills/build/scripts/verifier.py` `base_config`.

**Blocked by:** None

**Status:** ready-for-agent

- [ ] A Solo repo with an untracked config: bootstrap, doctor, init and `autopilot check` each say so, tested
- [ ] Autopilot refuses the ticket before any run starts, and `status --json` carries the reason
- [ ] A Solo repo with a committed config and a Team repo with an approved one start as before
- [ ] `python3 selftest.py` is green
- [ ] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2

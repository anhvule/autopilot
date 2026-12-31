# 03: A Solo repo whose config is not committed is refused early

**What to build:** Spec decision 4; rows 18 and 19. The glossary says a Solo repo commits its harness files and needs no Approved config. Nothing checks it: the trial's repo said `policy = "solo"` with `.harness/` untracked, every early warning stayed silent, and the Verifier refused the claim after two hours of run.

- `bootstrap`, `doctor`, `harness init` and `autopilot check` say plainly when a repo is Solo and its config is not on the base branch, and when it is a Team repo with no Approved config. Each names the way out: commit the files, or `harness approve-config`.
- A run does not start in such a repo: `init` refuses, and Autopilot refuses the ticket with that reason, so the owner hears it at the start and on the card.
- `approval.warning()` no longer returns nothing just because the policy says Solo.
- The Verifier's own refusal stays as the last line of defence, unchanged.

**Where it is today:** `skills/build/scripts/approval.py` `warning`, `missing`; `skills/build/scripts/bootstrap.py` (policy, the UNAPPROVED line, doctor's WARN); `skills/build/scripts/harness.py` `cmd_init`; `autopilot/autopilot.py` `check`; the Verifier's refusal in `skills/build/scripts/verifier.py` `base_config`.

**Blocked by:** None

**Status:** ready-for-human (built; the last box needs the overseer and trial 2)

- [x] A Solo repo with an untracked config: bootstrap, doctor, init and `autopilot check` each say so, tested
- [x] Autopilot refuses the ticket before any run starts, and `status --json` carries the reason
- [x] A Solo repo with a committed config and a Team repo with an approved one start as before
- [x] `python3 selftest.py` is green
- [x] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2

## Decided

- **One question, asked where the Verifier asks it.** `approval.refusal()` looks for a committed config on the remote's default branch, and on the base an approved copy names, as `verifier.base_config` does. What git tracks here does not count: a commit that is not pushed is no config to the Verifier. When the local copy of the branch has none, it is fetched first, so a pull request merged on GitHub counts at once. When the remote cannot be asked, what was fetched last decides.
- **A Solo repo needs the commit, also when a copy is approved.** Spec decision 4 says "without a committed config", so an approval does not stand in for it, although the Verifier would take it. The message for a Solo repo names the commit only, and the one for a Team repo `harness approve-config` only.
- **`bootstrap` and `doctor` say it and do not fail**: `UNCOMMITTED` and `WARN committed config` for a Solo repo, the known `UNAPPROVED` and `WARN approved config` for a Team repo. `bootstrap` writes the config, so it is never committed at that moment, and `doctor` warned before because the agent that runs it cannot settle this.
- **`init` refuses a new run** (exit 1) before it makes the run folder or the worktree, `--adhoc` and `--investigate` included. A run that has started is resumed.
- **Autopilot** asks once a pass for each repo that has a ready ticket. The sentence itself is the reason: in the notice, in `refusals` of `status --json`, on `start`'s line, and in `check`, which exits 1. No key was added. A run somebody started there is adopted as before. After the commit or the approval the next pass picks the ticket up. A config that cannot be read is a reason too, because `init` would refuse it.
- **An approved copy that is behind** the main checkout's file stays a warning, and runs start: the Verifier uses the approved copy.
- **The Verifier's refusal is unchanged.** Only its question for the default branch moved to `core.default_branch`, which both use.

## Shown by

- `tests/test_solo_config.py` and three tests in `autopilot/selftest.py`, committed first and seen to fail.
- Four tests of `tests/test_verifier.py` started a run with nothing approved, which no run can do now. They approve first and take the approval away once the run has started or claimed. What they check is the same.
- The full suite: 2077 tests, OK, on macOS with 4 jobs. The run before it had one failure, the fourth of those tests, whose set-up was then changed. Version 0.7.104.
- Open: the last box. The overseer opens the pull request after a review, and trial 2 shows it live.

## Known limits

- **A repo with no `.harness/config.toml` at all** still starts on the defaults, as before. `doctor` fails it. The ticket names Solo and Team repos only.
- **A repo whose base is not the remote's default branch, with the config committed on that base only**, is refused until the owner approves a copy, as the Verifier does. For a Solo repo the message then names the default branch, and committing the config there works too.
- **The trial's repo is refused until its `.harness/` is committed**, although it has an approved copy now. The spec plans that pull request after tickets 02 and 03.

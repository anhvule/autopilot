# 06: The Forward-port is settled by a choice, with no empty pull request

**What to build:** Spec decision 6; row 13. Every investigating Hotfix owes a second pull request. When the cherry-pick conflicts because `main` never had the code, the only way on was an empty commit by hand and an empty pull request.

- When the port conflicts, or none of the changed files exist on the base, the owner chooses: "nothing to port" or "bring it to the base". The wait names both, and `status --json` shows them as choices.
- "Nothing to port" is the owner's decision: an Owner token or the Owner channel records it, with their words. No commit by hand, no second pull request. The Hotfix's pull request body and the handoff say it, and the Forward-port reproductions are recorded as not applicable to the base with the reason.
- `done`, the Verifier and `cleanup` treat a recorded choice as a settled Forward-port.
- "Bring it to the base" keeps today's path.
- Glossary: "a Hotfix is not delivered until its Forward-port is settled: a second pull request, or the owner's recorded choice that there is nothing to port." Add a dated paragraph to ADR 0006 with the same.

**Where it is today:** `skills/build/scripts/forward_port.py` `owed`, `cmd_forward_port`, `_wait`, `reproduction_problems`, `never_on_main`, `done_problems`, `disclosure_problems`, `cleanup_problems`; the `done` gate in `skills/build/scripts/harness.py`; `skills/build/references/investigate.md`.

**Blocked by:** None

**Status:** ready-for-human (built; the last box needs the overseer and trial 2)

- [x] A conflict asks the choice; the choice needs the owner and is journaled with their words
- [x] After "nothing to port": no second pull request, `done` passes, the body says so, cleanup does not wait for a pull request
- [x] After "bring it": as before
- [x] A run cannot record the choice itself
- [x] Glossary and ADR 0006 changed
- [x] `python3 selftest.py` is green
- [x] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2

## Decided

- **A new Owner token verb, `forward-port nothing|bring "<words>"`**, applied with `harness owner <T> forward-port`. It is needed in every run, also one the owner drives: "nothing to port" lets a run past a gate, as a Waiver does. A `clear` is refused while the choice is open.
- **`status --json` shows it in `blocking_question`**, the field ticket 05 added, with `forward-port` as its `id`, two `choices`, and in each a new key `means`: one line on what follows. No other field was added, and there is no `question` beside it, because one tap cannot say which of the two.
- **`autopilot answer --choice 1|2`**, and `--words` may go with it. Without words the choice's own text is recorded. Words alone are refused, because they do not say which one. A question of the clarify file still takes one or the other.
- **When it asks:** the cherry-pick conflicts, or it applies and main has none of the changed files. The second is looked at after the pick, which is then taken back, so a conflict is always called one and the owner knows that "bring it" means resolving it by hand.
- **Only while nothing is carried.** Once a commit is on the Forward-port or its pull request is open, there was something to port, and a later conflict is resolved by hand as before.
- **After "bring it" on a conflict** the run waits again at once, now with the `git cherry-pick` command in the reason. That wait is a plain one, as before. An owner who resolves it by hand without choosing has chosen to bring it, as before.
- **After "nothing to port"** `forward-port` says so and exits 0, and `prove --forward-port` and `pr --forward-port` refuse. The Hotfix's body and the handoff need one line with `Forward-port: nothing to port`. The body is written before the question comes up, so the run updates it.
- **Not applicable** is a row in `verify/forward-port.jsonl` for each Reproduction on the Hotfix's build, with `result: not-applicable` and the owner's words.
- **The owner can change their mind** with another token, until something is carried. A redirect at the Diagnosis gate takes the choice away with the fix it was about.
- **A wait an older version left** (`forward-port conflict in …`) is the same question, so a run that waits today can be answered with either choice.
- **The Verifier did not change.** It has never asked about the Forward-port, so a settled one holds nothing up. A test holds that.

## Shown by

- `Asks`, `OnlyTheOwner`, `NothingToPort` and `BringIt` in `tests/test_forward_port.py`, `PortChoice` in `autopilot/selftest.py`, and one test each in `tests/test_hotfix_base.py` and `tests/test_gate_guard.py`. They were committed first. All but the Verifier's were seen to fail.
- One test was added with the code: a conflict is called one also when main has none of the files. The full suite found that the first version told the owner otherwise.
- The full suite: 2158 tests, OK, on macOS with 4 jobs. No test had to be run again by itself. Version 0.7.107.
- Open: the last box. The overseer opens the pull request after a review, and trial 2 shows it live.

## Known limits

- **The choice holds for later commits on the Hotfix.** A fix round after a review does not ask again, also when it changes a file main does have.
- **A Hotfix that only adds files asks**, although nothing conflicts, and so does one whose files main has under other names. The ticket's words cover both, and it costs one tap.
- **The choice is a key in the run's `state.yaml`.** The guard and `state --set` refuse to write it, and as ADR 0007 says that stops a fallible run and is no boundary. The Verifier does not check it.
- **`skills/build/references/run-files.md` still says that a Hotfix also writes `pr-body-forward-port.md`.** With nothing to port it does not. A change there puts the Reviewer scores out of date; add it with the next `harness eval`. `investigate.md` says it.
- **Tower has no button for it** and shows the text only.

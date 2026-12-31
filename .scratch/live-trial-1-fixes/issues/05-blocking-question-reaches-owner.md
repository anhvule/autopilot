# 05: A blocking question reaches the owner, and only the owner closes it

**What to build:** Spec decision 5; row 10. After "go" the run needed the release branch. The question was written to the Clarify file, set no wait, had no field in `status --json` and could not be answered through the Owner channel. The run closed it with `harness clarify answer --by owner`, citing a sentence of the owner from another run three weeks earlier.

- In a run Autopilot started, a blocking question sets an owner wait. `status --json` shows it with its text and its choices, additively; an earlier answer of the owner that fits is the first choice and is marked as theirs, with where it was said.
- `autopilot answer` can carry the owner's choice or words for it, as it does for a gate.
- In such a run `clarify answer` as the owner needs an Owner token or the Owner channel's answer; without one it is refused. In a session the owner drives themself nothing changes.
- With ticket 02's `[release] branch_template` set, the release-branch question is not asked at all.
- Add a dated paragraph to ADR 0007: a question is a gate like the others.

**Where it is today:** `skills/build/scripts/hotfix.py` `settle`, `target`; `skills/build/scripts/core.py` `add_question`; `skills/build/scripts/harness.py` clarify `ask` and `answer` (`--by`, `--source` as typed); `skills/build/scripts/owner_token.py` `open_question`, `tappable`, `answer_gate`; `autopilot/autopilot.py` `status_json`, `investigation`, `cmd_answer`.

**Blocked by:** None

**Status:** ready-for-human (built; the last box needs the overseer and trial 2)

- [x] A blocking question after "go" sets a wait and shows in `status --json` with choices, the owner's earlier answer first
- [x] The run cannot close it as the owner; the refusal names the token
- [x] `autopilot answer` closes it and the run goes on
- [x] An attended session answers as today
- [x] ADR 0007 has the paragraph
- [x] `python3 selftest.py` is green
- [x] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2

## Decided

- **"A run Autopilot started" is read from Autopilot's Ledger at the moment of the command**, not from a flag or a state key, which a run could leave out. An adopted, failed, lost or cleaned ticket is the owner's own again. The same id in another repo is not Autopilot's. A Ledger that cannot be read counts as Autopilot's.
- **The question is the wait:** `Q1: <its text>`. No state key was added. An older wait is never overwritten, because an answer to the question would end it too. The question follows once that wait is over, and so does a second question. An open Retry cap becomes the wait again after the answer.
- **`status --json` has a new field, `blocking_question`** (`mark`, `id`, `text`, `choices`), and no `question` beside it: a reader that knows only `question` would offer a tap that carries no answer. A choice is `{"text"}`, and an earlier answer of the owner is first and has `owner_said`: the place, with their words.
- **`autopilot answer` takes `--choice <n>` or `--words`.** The mark covers the question and its choices, so a number never means another choice. `--words` without `--gate` is still a usage error for anything else.
- **A new Owner token verb, `answer <Qn> "<words>"`.** In such a run any answer to a blocking question needs it, whatever `--by` says, and so does any other answer in the owner's name. The token's words are the answer. `clear` is refused while a question is the wait.
- **An earlier answer is only offered.** For the release branch the harness looks itself, because the run is not awake between the go and the question: in the other runs' `inputs.md`, up to where handed-over evidence starts, and in answers of the owner in `clarify.md`. It offers a branch named there only when the Hotfix can target it now. For any other question the run gives it with `--earlier` and `--said`, and the harness checks that the owner's words are there. An answer an Autopilot run typed as the owner, as in the trial, does not count.
- **A single option is a description, not a choice.** The release-branch question had the options "name an existing branch / create it yourself", which would have made two buttons that answer nothing.
- **Autopilot tells a new question of a ticket that is blocked already.** After a go through Roci the ticket went from one wait to the next between two passes, and the loop said nothing. This was the second half of row 10.
- **A run cap stays noted when a question follows it.** The cap's message to stop may still be queued in a busy window, so the answer to the question has to tell the run to go on. The full suite found this.
- **With a hub too.** The spec says always. The hub can still write its answer, and the owner then ends the wait with one tap.

## Shown by

- `tests/test_owner_question.py`, and `BlockingQuestion` in `autopilot/selftest.py`, which replays the trial: the go through Roci, the notice, the choice, and the run told to go on. Both were committed first and seen to fail.
- `python3 selftest.py --jobs 3`: 2130 tests, OK. A run before it failed in three files, all from this change: a phrase cut from the build skill, the stale reviewer score, and the run cap that a following question forgot. Each is fixed, and the last has its own test in `tests/test_gate_answers.py`.
- Two of the tests committed first were changed with the code: one started from a state that shows no button, and one counted `Q1` in the output where it meant that the question is said once.
- Open: the last box. The overseer opens the pull request after a review, and trial 2 shows it live.

## Known limits

- **With `[release] branch_template` set the question is not asked when the template gives a branch that exists and holds the deployed commit.** It is still asked when that branch is missing, or when the deployed ref is a bare sha that fills no slot: the run never creates a branch and does not guess one. Two older tests hold that.
- **The clarify file can be edited by hand**, by the run as well. The wait then stays, and the owner gets a plain "Clear the wait". The guard does not watch that file. ADR 0007 says why this is not the boundary.
- **A question an older version asked in an unattended run** waits as `clarify` until something ends another wait or the run asks again.
- **Tower has no button for it** and shows the text only. It does not run where Roci is the Owner channel.
- **`skills/build/references/run-files.md` does not name the exception.** It says how an answer is recorded, which still holds for a run the owner drives. A sentence there makes the saved code-reviewer score out of date and `test_eval` fail, and a new score takes a paid `harness eval`. The build skill's step 5 and `owner.md` say it, and the refusal names the token. Add it with the next `harness eval`.

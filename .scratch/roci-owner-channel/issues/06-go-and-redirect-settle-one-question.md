# 06: `go` and `redirect` end only the wait they answer

**What to build:** `harness owner <T> go` and `redirect` answer the diagnosis gate, but they clear whatever the run waits on when they are applied. A question the run asked after the owner's token was made is cleared unseen, and so is a run cap, so that a run past its cap goes on. The answer to the gate must stand, and every other question must stay open.

Found while building [05](05-wait-clear-settles-one-question.md), where the table under "The other verbs" has it. It is wider than the gap 05 closed: from the moment the token is made, up to 15 minutes, not a tenth of a second. A Retry cap and a round cap stay open already.

**Blocked by:** 05.

**Status:** done

- [x] A question asked after the token was made stays open with all its fields, and the answer to the gate is applied
- [x] A run cap stays open whenever it was set: only `wait clear`, or "Clear the wait" in Roci or Tower, lets a run go on past it
- [x] The command says what the run still waits on, and the run does not go on as if nothing were open
- [x] The gate's own wait ends as before, also when the run records it just after the token was made
- [x] `stop` is looked at again, and changed or left with the reason
- [x] An ordinary `go` and `redirect` work as before; `python3 selftest.py` passes; plugin version bumped

## Decided

- **The token remembers what the run waited on.** `owner_token.wait_mark` is 05's mark, for a wait on the hub too. `go` and `redirect` keep it as `question`. A `stop` needs none.
- **`diagnosis.ends_wait` says which wait ends:** the gate's own (`harness wait <T> owner "diagnosis"`), whenever it was recorded, or the one with the token's mark. Never one whose reason starts with `run cap: ` (`core.RUN_CAP`, which Autopilot writes it with too). A token of an older version has no mark, so it ends only the gate's own wait.
- **An open question never refuses the answer.** The verb is applied, exits 0 as before and uses its token.
- **One write.** The gate's values and the end of the wait are written together, under `r.hold()`. `hotfix.move` runs git, so it comes before.
- **What must still be true at that write**, checked there again:
  - For all three verbs: the run is not claimed or delivered, and the owner has not given another answer to the gate since. Before, an answer that was slow could undo a later one: a `redirect` made a run active again that the owner had just stopped. Now the slow one says `too late`, exits 3 and its token is spent. This is about two answers to the same gate, not about a question.
  - For a `go`: the Diagnosis and contract are the ones the token is for, their cold read is clean, and the deployed ref and the Probe cap are the same. Else the `go` is refused with exit 1, and the token is kept.
- **The owner and the run are told** in one line, `STILL OPEN, and the go does not answer it, so stop here until it is answered: ...`. It names every open wait and cap. `references/investigate.md` says what to do then.

## Looked at

- **What stops the run.** `build_problems` looks at the gate only, so `intent` and `pr` do not refuse under an open wait. That is so for every run and every wait: the run ends its turn, and `done` refuses through `owner_wait_problems`. A Retry cap refuses its own checks. Left as it is.
- **Autopilot.** The state keeps `waiting`, so a pass leaves the ticket blocked and sends nothing. After the clear it tells the run once to go on, in a busy window too, because `run_cap` is still on the record. Nothing there had to change. Autopilot adopts an investigate run and never caps an adopted one, so a run cap on one is rare.
- **`stop`** still ends whatever is open. The run is over, and an open wait on it would show as "needs you" for nothing. The harm found is small: a stopped run that gets a `go` or `redirect` later has no run cap left. That takes two answers of the owner. Its second write is gone: that one cleared the wait again.

## Shown by

- `tests/test_gate_answers.py`. A second process asks at every read and write of both verbs, and each time the lock is let go: a plain question, a run cap, a Retry cap, a round cap and a question to the hub. The rest puts each of them between the token and the command, and has the waits that were open before it, a gate wait recorded late, an old token, Autopilot's pass before and after the clear, and each thing that can change before the write.
- With the first version of the file, 162 cases failed before the change, on the missing behaviour. The tests for a later answer, a new cold read and Autopilot came after that. The first and the last were seen to fail too; of the new cold read, only the part with an open finding was.
- Each safety was taken out once in a copy, 28 in all. Six were missed the first time. One was not needed and went, one showed that a slow `redirect` or `stop` could undo a later answer, and three more got a test. The one still not caught changes nothing: whether the run was stopped is read at the write, but only another answer to the gate can change that, and it is refused before.
- The full suite: 1872 tests, OK, on macOS.

## Known limits

- A run has one place for a question (05). When the run itself records its gate wait over an open run cap, the run cap is gone before the answer comes. Autopilot tells a run at its cap to record no wait.
- A round cap stays open and is named, but when its own wait was open at the token, that wait ends, as before. The owner then answers it from a terminal.
- After a `redirect`, and before any answer, Roci and Tower show no button for what an investigate run waits on, a run cap too. The owner clears it from a terminal. As before.
- When the question changes while Autopilot has the ticket as blocked, its notice still names the old one. As before, for every run.
- A `go` that is refused at the write may have moved the worktree to its base already. The next `go` moves it again.
- Two answers with the same verb on the same Diagnosis cannot be told apart, so the second is just applied again.
- The gate's own wait is known by its exact reason, `diagnosis`, as `references/investigate.md` has it. When a run words it otherwise and records it after the token was made, it stays open after the answer, and the owner clears it: with a tap after a `go`, from a terminal after a `redirect`. Recorded before the token, any wording ends.
- When a plain question is asked after Autopilot already told the owner about the gate, Roci and Tower have no button for it once the `go` is applied, because their notice names the old question. The owner clears it from a terminal. A run cap has its button. (Read in the code, not tried.)
- No test would notice if the check for a later answer compared only the verb and not the Diagnosis it was for.

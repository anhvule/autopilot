# 05: `harness wait <T> clear` settles only the question its token is for

**What to build:** `harness wait <T> clear` reads the open question, uses the Owner token and then writes the state. A question the run asks between that read and that write is cleared too, though the owner never saw it. The verb must check the question again when it writes, or do both under one lock that `harness wait <T> owner` takes too.

Found in the review of [02](02-autopilot-answer.md). The window was about a tenth of a second there (median 73 ms, on a throwaway repo). It is older than 02, and is the same for a tap in Tower, `autopilot answer` and `harness owner-token`. 02 closed the part before the token is made.

**Blocked by:** 02.

**Status:** done

- [x] A question asked between the read and the write stays open, and the command says that it came too late
- [x] `autopilot answer` then exits 3, and Tower says "already answered or no longer open"
- [x] The token used for it is spent, and applies to nothing else
- [x] `owner <T> another-round` is checked for the same gap, and closed or shown not to have it
- [x] An ordinary answer works as before; `python3 selftest.py` passes; plugin version bumped

## Decided

- **One lock for the state file, in one place:** `core.hold_state`, or `with r.hold():` on a run. `Run.set` takes it for its own read and write. A command whose write depends on what the state says takes it around both. A lock in each verb would not have been enough: `Run.set` writes the whole file, so any other writer, `harness lane` too, could put back a state from before the question.
- **It locks the run folder itself** (`flock` on `task/<T>/`), so there is no lock file. A process that dies lets go. One that hangs makes the next writer fail after 5 seconds (`core.STATE_WAIT`), with a line that says so. An answer that fails that way keeps its token: nothing was changed, and the question is still open.
- **It cannot deadlock.** One block may be inside another in the same thread. No other lock is taken while it is held: the answer lock, the run lock, the Verifier's lock and the guard's lock for a transaction tap all come before it. Nothing slow runs inside: no command, no git, no review. `wait clear` also writes its journal line and drops its Needs-you lines there, so that it never drops the line of a cap that opens next.
- **It costs about 0.02 ms** for an ordinary `Run.set`: 0.25 ms instead of 0.23 ms (median of 3,000, three times).
- **`owner_token.still_asked`** is the check at the write, for `wait clear` and `another-round`. When the question is not the one the token was used for, it raises `Closed`, and nothing is written, not even in the journal.
- **Exit code 3**, "waiting on a question", for an answer that came too late. `harness` prints what the run waits on now. `use` does not give the token back then. A token that was already old when the command started is refused with exit 1 and not used, as before.
- **`owner_token.answer`** says too late whenever its verb did not end well, or did not use its token, and the question is gone. Before, it said "not answered" for some of those.

## Every place that writes what `question()` reads

The fields are `waiting`, `waiting_reason`, `waiting_since`, `waiting_cap`, `review_cap_head`, `review_cap_round` and `review_extra`. "Held" means that the check and the write are one step now.

| Where | What it did | Now |
|---|---|---|
| `Run.set`, `state --set`, `owner fix` making a run active again | read the state, then wrote the whole file: any of them could lose a question | held |
| `harness wait clear` | cleared what was open at the write | held, and checks the question again. Without a token too: it never clears an owner's question that came since |
| `owner another-round` (`allow_round`, `end_cap_wait`) | gave the extra round to a newer cap, and could end a newer wait | held, and checks the question again |
| `harness wait clarify` | could replace an owner's question | held |
| `clarify ask`, `clarify answer` | the same, and could clear one | held |
| the end of a run (`close_run`) | could clear an owner's question | held |
| `release_wait`, and `forward-port` that goes on | could clear a newer wait, or lose the reason of one | held; the reason is checked inside |
| the end of the extra round (`end_round`) | could lift a cap opened since | held, and only for the cap it saw |
| a passing Verification (`verifier.settle`) | could lift a cap the run opened since | held |
| `ci-fix` after a delivery (`reset_cap`) | looked for a cap, asked GitHub, then lifted any cap | held; a cap opened since stays |
| `sync` and `ci-fix` that wait on the owner | looked for an open question, ran git or `gh`, then replaced any | held; a question asked since stays, and they say that theirs was not asked |
| a Retry cap (`write_needs_you`) | two at once kept one class | held; both are kept |
| the round cap (`open_cap`), `wait owner`, a `forward-port` conflict | write a question of their own | one write. The newest question takes the place of an older one, as before; a Retry cap and a round cap stay on record |
| `harness init` | writes a new run's state | unchanged: nobody can ask before it |
| `owner go`, `redirect`, `stop`, and `fix` through `reset_cap` | clear or lift what is open | not fixed here: below |

## The other verbs

Looked at, not fixed, as the brief says. `redirect`, `stop`, `fix` and `lane` were tried on a throwaway repo; `go` runs the same lines as `redirect`.

| Verb | Same gap? | Harm |
|---|---|---|
| `go`, `redirect` | Yes, and wider: from the moment the token is made. They clear any owner wait, a run cap from Autopilot too | The owner is never asked, and a run past its run cap goes on. A Retry cap and a round cap stay open |
| `stop` | Yes, the same | Small: the run is stopped. The question is gone, and an open Retry cap with it |
| `fix` | Yes: it lifts a round cap opened after its token was made | Findings of that round are not put to the owner. A `fix` starts the rounds over anyway, so a later round still sees them |
| `lane quick` | Yes, for the Lane: an escalation between the read and the write is lost. A plain `harness lane` that decides quick has it too, without a token | A run that just became full is quick, with fewer reviewers. Its reason is gone from the state, not from the journal |
| `device-result`, `waive`, `accept-retry-pass`, `dismiss` | No | They touch no question. Each token is bound to its item, row or finding |

## Shown by

- `tests/test_late_answers.py`. `Interleaved` has a second process ask at every read and every write of the state, and each time the lock is let go, one at a time, with a plain question, a Retry cap and a round cap. It covers each command of the first table that could lose a question. Before the change about 200 of its cases failed at a read or a write (the reviewer counted 192 with the first version of the file). `ManyAtOnce` has six processes at once for 4 seconds, twice. `TooLate` and `TheLock` have the messages, the token, a holder that hangs and one that dies.
- `Answer` in `autopilot/selftest.py` and `AnswerTap` in `tower/selftest.py`: a question asked while the verb runs, for both verbs in Tower.
- Each safety was taken out once in a copy, 29 in all, and a test failed for it. Two were missed at first, and got a test.

## Known limits

- A run has one place for a question. When it asks two, the newer takes the place of the older, and the owner sees only that. Caps stay on record.
- `handoff.md` is not under the lock, except where `wait clear` changes it. Two caps at the same moment can lose one of the two Needs-you lines. Both caps stay in the state.
- When the owner answers one question in a terminal and by a tap at the same moment, one command may use the token of the other. The question is answered once, and either command can say that it did it.
- When `another-round` is applied and its command then crashes, for example while it writes the scorecard, `autopilot answer` says too late, not applied. The round is allowed.
- The lock was tried on macOS by hand and by CI on Linux. A run folder on a network drive (NFS) may refuse it, and every state write there would then fail.
- When something else is asked while `ci-fix --rerun` waits on the owner, the line about the run it could not restart is only printed. The next `ci-fix --rerun` says it again.
- `ManyAtOnce` checks less strictly than its first version: with an answer in the terminal in the mix, it shows that nothing is told as applied that was not, and not the exact count. That is the third limit above.

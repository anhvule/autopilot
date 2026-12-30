# 02: `autopilot answer`

**What to build:** `autopilot.py answer <T> --question <mark> --via <name>` gives the owner's answer to the question `status --json` showed. It mints an Owner token and applies its verb at once. See ADR 0008.

- It is what `handle_answer_tap` in `tower/tower.py` does today. Move that to one shared place and let Tower call it too.
- The mark must match what the run asks now. An answer to an old, answered or changed question exits non-zero and changes nothing.
- The verb is not an argument: the open question decides it. Today that is one more Review round, or ending the wait.
- `--via` is recorded as who made the token, as Tower records `tower`.
- When the verb is refused after the token was made, the token is spent, as in Tower.
- It does not write the ledger, so it works while `autopilot run` holds the lock. The next pass sees that the run goes on.
- The guard (`skills/build/scripts/gate_guard.py`) refuses this command in a run's session, however the script is named or reached, as it refuses `owner-token`. It stops a fallible run and is not the security boundary (ADR 0007).

**Blocked by:** 01 (`status --json` gives the mark).

**Status:** done

- [x] A matching answer ends an owner wait, and one allows another Review round
- [x] A second answer with the same mark exits non-zero and changes nothing
- [x] An answer with an old mark exits non-zero after the run has asked something newer
- [x] A ticket the ledger does not know, or one that waits for the owner's words, is refused with the reason
- [x] A refused verb leaves no usable token behind
- [x] The guard refuses the command in a run's session, with a test for each way of writing it that the `owner-token` tests cover
- [x] The "Clear the wait" hints that name only Tower also name this way
- [x] "Owner token" in CONTEXT.md names this source too
- [x] Tower's selftests pass; `python3 selftest.py` passes; plugin version bumped

## Decided

- The shared part is `owner_token.answer`: it checks the mark, mints the token, applies the verb and spends what is left. Tower's `handle_answer_tap` and `cmd_answer` in `autopilot/autopilot.py` call it.
- **The shared part asks the run, not the Ledger's status.** The Ledger is as old as the last pass, and the mark already names one question of one run. A tap between two passes on a question that is still open is a good answer whatever the Ledger says by then, and one on an answered question fails on the mark. A status check there would only refuse good taps. `autopilot answer` checks the status itself, through `open_question`, because for it "open" is what `status --json` shows.
- **Exit codes:** 0 applied, 1 not applied for a reason the line gives, 2 a wrong command line (argparse), 3 too late. 3 means that the question with this mark is not open any more. A mark that never existed gives 3 too, because nobody can tell it from an old one. An empty mark is a wrong command line. A wait that needs the owner's own words gives 1 for its own mark, and 3 for the mark of an older question; the line then says what the run waits on now.
- **Words:** `answered through <name>`, in the token and in the journal. The token's `by` is the name.
- `--via` takes letters, digits and dashes, at most 20. `tower` is refused, and `owner` too: that is what `harness owner-token` records for the owner's own terminal.
- **One answer at a time for each ticket.** `owner_token.answer` holds a lock file of its own beside the ticket's tokens while it checks, mints and applies. The second answer waits, looks again and is too late. It waits at most 10 seconds (`verification.ANSWER_WAIT`), so an answer that hangs does not hold up Tower's loop: then it exits 1 and nothing is applied. Without it two processes were both told that their answer was applied. It is not Autopilot's lock and not the run's.
- **A token is made only for the question whose mark was given.** `mint` gets the mark, and refuses when the run asks something else at the moment it reads the state (review of 02). Before, it took whatever the run asked then, so an answer to one question could clear the next.
- **A Ledger of the wrong shape** is read by `readable` in `autopilot/autopilot.py`, for `answer` and `status --json`. It checks only the fields those two read. `run` and the board read the Ledger as before.
- The session check is the one of `harness owner-token` (`session.inside_run`). The guard's rule is besides it.

## What differs

- The brief says that the command takes no lock. It takes none that a pass or a run holds, but it does take the one above: the rule that two answers must not both be applied could not be kept without one.
- Tower says "already answered or no longer open" when the wait was cleared elsewhere between its check and its verb. Before, it said "wait cleared" for a tap that did nothing and left that tap's token usable. That was a bug. Its other replies are word for word the same.
- The guard now also sees `--` before the command and a dotted `python3 -m`, for `harness` as well.
- A `config.toml` that cannot be read is one line on stderr and exit 1, for every Autopilot command. It was a traceback, also with exit 1.

## Shown by

- `Answer` in `autopilot/selftest.py`, on a real run, with two processes for the answers at the same moment.
- `AnswerAtOnce` and `WaitingRun` in `tests/test_owner_token.py`. The second has the two safety checks of `waiting_run` that had no test; each test fails without its check.
- `OwnerVerbs` in `tests/test_gate_guard.py`, and `HarnessRepos` in `tests/test_fast_path.py`: outside a harness repo the guard lets the line through, as it does `owner-token`. The session check still refuses there.
- `AnswerTap` in `tower/selftest.py`: the tests that were there are unchanged. New ones have a run that cannot be found, a wait that ended elsewhere, a question that changes while the token is made, and another answer that hangs.
- A verb refuses a token whose question is no longer open: `Tokens.test_a_token_does_not_answer_a_later_question` had that for `clear`, and `AnswerAtOnce.test_a_verb_refuses_the_token_of_a_question_that_is_no_longer_open` has it for both verbs.

## Known limits

- The program that calls this must not run under an agent session: with `CLAUDECODE` or a like variable in its environment it is refused. Ticket 04 has to call it from Roci's own process.
- A process killed between the token and the verb leaves the token until its 15 minutes are over. It fits that one question only. Tower had this too.
- `harness wait <T> clear` reads the question, uses the token and then writes the state. A question the run asks between that read and that write is still cleared. That is inside the verb and older than this ticket: a token from `harness owner-token` has it too. (Closed by [05](05-wait-clear-settles-one-question.md).)
- When the run asks something else while its review cap is still open, an answer that allows one more round is applied, and the newer question stays open.
- The 10 seconds are for the wait on another answer. An answer whose own `harness` command hangs has no limit, as before.
- An answer in the owner's terminal does not take the answer lock. When it comes at the same moment, the token still works once, and the loser is told that it was too late or refused.

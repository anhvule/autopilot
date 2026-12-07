# 10: `harness clarify answer`

**What to build:** Gap G14. `harness clarify` has `ask` and `status` but no `answer` (`harness.py:1916`), so JAC-6's answer was written into `clarify.md` with an inline Python edit. Add `harness clarify <T> answer <Qn> "<text>" --by owner --source session|linear|telegram`. It sets the question's status, answer, who answered, the source and the time, and journals one line. Answering an unknown or already-answered question exits non-zero, unless `--replace` is given, which keeps the old answer in the journal.

**Blocked by:** None.

**Status:** done

`harness clarify <T> answer <Qn> "<text>" --by <who> --source session|linear|telegram` sets the question's status, answer, who answered, the source and the time, and journals one line. The text is one line: a line break is refused, and the message says to join breaks with spaces. An unknown question, or a second answer without `--replace`, exits non-zero and leaves the file and the journal unchanged. `--replace` writes the new answer and keeps the old text in the journal. The last blocking answer clears a clarify wait. Answering the question the wait names points the wait at a question that is still open. Answering a different question leaves the wait where it is. The build skill says to use the command and never edit the clarify file by hand. The version is `0.7.9`.

- [x] `answer Q1` updates `clarify.md` and journals it; `status` then shows Q1 answered
- [x] An unknown question id exits non-zero
- [x] A second answer without `--replace` exits non-zero; with it, the journal keeps the old text
- [x] The build skill says to use the command, never a hand edit
- [x] `python3 selftest.py` passes — Linux Python 3.12: 630 passed, 11 failed. The 11 are `test_entry_launcher`, which stop in setUp because this machine has no Python older than 3.11 (ticket 01). `tests/test_harness.py` `ClarifyAnswer`: 9 passed.

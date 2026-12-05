# 10: `harness clarify answer`

**What to build:** Gap G14. `harness clarify` has `ask` and `status` but no `answer` (`harness.py:1916`), so JAC-6's answer was written into `clarify.md` with an inline Python edit. Add `harness clarify <T> answer <Qn> "<text>" --by owner --source session|linear|telegram`. It sets the question's status, answer, who answered, the source and the time, and journals one line. Answering an unknown or already-answered question exits non-zero, unless `--replace` is given, which keeps the old answer in the journal.

**Blocked by:** None.

**Status:** ready-for-agent

- [ ] `answer Q1` updates `clarify.md` and journals it; `status` then shows Q1 answered
- [ ] An unknown question id exits non-zero
- [ ] A second answer without `--replace` exits non-zero; with it, the journal keeps the old text
- [ ] The build skill says to use the command, never a hand edit
- [ ] `python3 selftest.py` passes

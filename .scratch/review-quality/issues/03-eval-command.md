# 03: An eval command scores a reviewer

**What to build:** A contributor can run one command that puts a reviewer in front of a planted bug and a clean diff, and get a Reviewer score. The score is saved with a fingerprint of what was scored, and `selftest.py` fails when a scored reviewer has changed since. This ticket proves the whole path with two cases. Ticket 04 adds the rest and the baseline. The selftest never calls a model. See review roadmap Q6, and spec stories 6 and 9–16.

**Blocked by:** None (can start immediately)

**Status:** done

**Scored on 2026-12-29** through [live-proving 02](../../live-proving/issues/02-reviewer-baseline-scores.md): `fresh-eyes-reviewer` ran on all 14 cases, 10 of 11 bugs caught and no false alarm. On this ticket's two cases, the clean one was clean, and `amount-hint` counts as caught by the 5-line rule only: the wrong hint itself was filed as P3, below the P2 this ticket asks for (see live-proving 02, Known limits). [#136](https://github.com/anhvule/autopilot/pull/136) lists the result.

The two cases: a hint that tells the user to type an amount in a way that saves 100× the value (the real JAC-6 miss, P2 or higher, `data-integrity`), and one clean diff.

- [x] A case holds a base tree, a change, the contract and intent the code reviewer needs, and the expected file, line and lowest severity; a clean case expects nothing
- [x] The command runs a reviewer from its own agent file, with its own model and effort, cold, in a throwaway git repo built from the case
- [x] The inputs match a real run; `fresh-eyes-reviewer` gets no contract or run folder
- [x] A bug counts as caught when a finding names the file within 5 lines at the expected severity or higher; a P1 or P2 on a clean case is a false alarm
- [x] The command can run one case or one reviewer, and can repeat cases
- [x] A reviewer that crashes or writes invalid output is an error: it is never a miss or a clean result, and no score is saved
- [x] The score file records, per reviewer: fingerprint, model, caught, missed cases, false alarms and date
- [x] The fingerprint covers the agent file, the findings schema it follows, and the case set
- [x] `selftest.py` fails when a scored reviewer's fingerprint is out of date, naming the reviewer and the command to run
- [x] A score worse than the saved one is refused unless a written reason is given, and the reason is stored with it
- [x] The command reaches the model through the harness's existing override for the model program, so tests can replace it
- [x] One real run of `fresh-eyes-reviewer` on both cases is in the PR as proof; ask the owner before running it
- [x] "Reviewer score" is added to CONTEXT.md, and the README names the command
- [x] Selftests use a fake reviewer for caught, missed, false alarm, crash, broken output, an out-of-date fingerprint, and a worse score with and without a reason; `python3 selftest.py` passes; plugin version bumped

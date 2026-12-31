# 05: A blocking question reaches the owner, and only the owner closes it

**What to build:** Spec decision 5; row 10. After "go" the run needed the release branch. The question was written to the Clarify file, set no wait, had no field in `status --json` and could not be answered through the Owner channel. The run closed it with `harness clarify answer --by owner`, citing a sentence of the owner from another run three weeks earlier.

- In a run Autopilot started, a blocking question sets an owner wait. `status --json` shows it with its text and its choices, additively; an earlier answer of the owner that fits is the first choice and is marked as theirs, with where it was said.
- `autopilot answer` can carry the owner's choice or words for it, as it does for a gate.
- In such a run `clarify answer` as the owner needs an Owner token or the Owner channel's answer; without one it is refused. In a session the owner drives themself nothing changes.
- With ticket 02's `[release] branch_template` set, the release-branch question is not asked at all.
- Add a dated paragraph to ADR 0007: a question is a gate like the others.

**Where it is today:** `skills/build/scripts/hotfix.py` `settle`, `target`; `skills/build/scripts/core.py` `add_question`; `skills/build/scripts/harness.py` clarify `ask` and `answer` (`--by`, `--source` as typed); `skills/build/scripts/owner_token.py` `open_question`, `tappable`, `answer_gate`; `autopilot/autopilot.py` `status_json`, `investigation`, `cmd_answer`.

**Blocked by:** None

**Status:** ready-for-agent

- [ ] A blocking question after "go" sets a wait and shows in `status --json` with choices, the owner's earlier answer first
- [ ] The run cannot close it as the owner; the refusal names the token
- [ ] `autopilot answer` closes it and the run goes on
- [ ] An attended session answers as today
- [ ] ADR 0007 has the paragraph
- [ ] `python3 selftest.py` is green
- [ ] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2

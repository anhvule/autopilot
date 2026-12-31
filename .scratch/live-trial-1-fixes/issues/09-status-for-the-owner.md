# 09: Status says what the owner must run, that a ticket is being verified, and whether a loop runs

**What to build:** Spec decision 9; rows 1, 12, 25 and 28. The Owner channel can only show what `status --json` gives it. Today a blocked ticket carries one line of text, a Verification in flight looks like nothing, and nothing says that no loop is running.

- A ticket that waits on something only the owner's terminal can do carries the command to run, as its own field, beside one sentence of what happened. The Verifier's refusals and its "sent back" give both.
- A blocked ticket's text says what happened and what the tap does, not the last log line. The last line stays available as evidence.
- A ticket whose claim is being verified has a state of its own while the Verifier runs, also when the owner started `harness verify` by hand.
- The status says whether a loop is running, and for a waiting request that it waits for a loop.
- All additive: no new version, no key renamed, a reader that does not know the fields sees nothing it cannot read.

**Where it is today:** `autopilot/autopilot.py` `status_json`, `settle_claim`, `Real.verify`, `looping`, `cmd_start`; `skills/build/scripts/harness.py` `failure_evidence`, `write_needs_you`; `skills/build/scripts/owner_token.py` `tappable`.

**Blocked by:** None

**Status:** ready-for-agent

- [ ] Each of the four shows in `status --json`, with a test per case
- [ ] The version is unchanged and an old reader's fixture still parses
- [ ] The trial's three blocked states (cap, port conflict, unapproved config) each give a sentence, and a command where one exists
- [ ] `python3 selftest.py` is green
- [ ] `CONTEXT.md` and the docs that describe this say what the code now does
- [ ] Lands as its own branch and pull request; seen working live in trial 2

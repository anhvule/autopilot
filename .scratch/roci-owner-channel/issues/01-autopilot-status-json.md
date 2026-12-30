# 01: `autopilot status --json`

**What to build:** `autopilot.py status --json` prints one JSON object that says where every ticket stands, for a program to read. `status` without the flag stays as it is. See ADR 0008.

- The object has `version` (1) and `tickets`. Refusals are in it too: a ticket that was not picked up, with its reasons.
- Each ticket has its id, repo, title, status, the reason or detail behind that status, the PR's URL when there is one, the Verdict when delivered, and its usage when counted.
- A blocked ticket that one tap can answer also has `question`: the mark, the verb and the button's label. They come from `owner_token.tappable` and `owner_token.question`. A blocked ticket with no such answer has the reason and no `question`.
- Tower's `waiting_run` and `answer_buttons` do the same work today. Move what both need to one place, so Tower and this command cannot disagree.
- It reads only. It takes no lock, so it works while `autopilot run` holds one, and it writes nothing.
- A run folder that is gone or cannot be read costs that ticket its `question`, never the whole answer.

**Blocked by:** None (can start immediately).

**Status:** ready-for-agent

- [ ] The output is valid JSON with `version` 1 in each of these cases: no ledger, an empty one, and one ticket in every status
- [ ] A blocked ticket has a `question` exactly when Tower would show a button for it, with the same verb and mark
- [ ] A ticket that was refused is listed with its reasons
- [ ] It works while another process holds `autopilot.lock`, and changes no file
- [ ] One unreadable run folder does not hide the other tickets
- [ ] The fields are described in `skills/autopilot/SKILL.md`
- [ ] Tower's selftests pass unchanged; `python3 selftest.py` passes; plugin version bumped

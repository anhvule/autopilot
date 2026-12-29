# 01: `autopilot status --json`

**What to build:** `autopilot.py status --json` prints one JSON object that says where every ticket stands, for a program to read. `status` without the flag stays as it is. See ADR 0008.

- The object has `version` (1) and `tickets`. Refusals are in it too: a ticket that was not picked up, with its reasons.
- Each ticket has its id, repo, title, status, the reason or detail behind that status, the PR's URL when there is one, the Verdict when delivered, and its usage when counted.
- A blocked ticket that one tap can answer also has `question`: the mark, the verb and the button's label. They come from `owner_token.tappable` and `owner_token.question`. A blocked ticket with no such answer has the reason and no `question`.
- Tower's `waiting_run` and `answer_buttons` do the same work today. Move what both need to one place, so Tower and this command cannot disagree.
- It reads only. It takes no lock, so it works while `autopilot run` holds one, and it writes nothing.
- A run folder that is gone or cannot be read costs that ticket its `question`, never the whole answer.

**Blocked by:** None (can start immediately).

**Status:** done

- [x] The output is valid JSON with `version` 1 in each of these cases: no ledger, an empty one, and one ticket in every status
- [x] A blocked ticket has a `question` exactly when Tower would show a button for it, with the same verb and mark
- [x] A ticket that was refused is listed with its reasons
- [x] It works while another process holds `autopilot.lock`, and changes no file
- [x] One unreadable run folder does not hide the other tickets
- [x] The fields are described in `skills/autopilot/SKILL.md`
- [x] Tower's selftests pass unchanged; `python3 selftest.py` passes; plugin version bumped

## Decided

- The shared part is `owner_token.waiting_run` and `owner_token.open_question`. Tower's `answer_buttons` and `handle_answer_tap` call them, and so does `status_json` in `autopilot/autopilot.py`. Autopilot does not import Tower.
- Refusals are a list of their own, `refusals`, beside `tickets`. "Refused" is not a Run status, and as one it could clash with a status added later. A ticket that was refused first and adopted later is only in `tickets`.
- The reason is the field `detail`: the Ledger's own words, the ones a Tower button is checked against. So a `question` always belongs to the `detail` beside it.
- An adopted run that ended on a Verdict has the status `delivered`, as on the board.
- `usage` has `tokens` and `seconds`, both whole numbers.
- `tickets` and `refusals` are always there, also when empty. Every other field without a value is left out.

## What differs

- Two things the Ledger did not have are now kept there, by the loop and not by this command. `pr` is the run's PR, so it shows also when the run folder is gone. A failed dispatch now has its `detail`; before, only the notification said why. Tower's notice for a failed dispatch therefore says the reason too, where it had only the ticket id. Its buttons are the same.
- A run folder Tower cannot read (no permission, no text) now gives no button. Before, it ended Tower's pass with an error.

## Shown by

- `StatusJson` in `autopilot/selftest.py`: every status read from the source and one that does not exist yet, the fields and that the skill names them, refusals, a held lock with no file changed, four kinds of unreadable run folder, a repo that cannot be read, a broken Ledger, nothing private in the output, and the board as it was.
- `Loop` there: the kept `pr` and the reason of a failed dispatch.
- `AnswerTap` in `tower/selftest.py`, on a real run: in eight cases the `question` has the same mark, verb and label as Tower's button, or both have none. This test is new; the Tower tests that were there are unchanged.

## Known limits

- A ticket from before this version has no `pr` until the next pass. One that was already cleaned never gets it.
- While a PR stays red and other checks fail, `detail` keeps the first ones. The board shows the current ones. A new `detail` is a new notice, so this follows what the owner is told.
- `detail` is a notice's own words. No field is a path, but a notice can name one, as when it gives the owner a command to type.
- A refusal keeps every reason since the last pickup or `reset`, also one that no longer holds, because the Ledger does.
- Not in it, because the ticket does not ask: that Autopilot is paused, that Linear cannot be read, and that a ticket is not watched because its repo is gone from the config. The owner gets a macOS notification for the last two. Ticket 04 may want them.

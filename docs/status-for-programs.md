# What `autopilot status --json` says, for a program that reads it

For whoever writes a program that reads the status, such as Roci's pack. Look here for what was added since your program was written: the newest key is first, with the version of this plugin that added it. `skills/autopilot/SKILL.md` describes each key in full, under "status for a program".

- Keys are only added. None is renamed or removed while `version` is 1, so a program skips a key it does not know.
- Except for `version`, `looping`, `tickets` and `refusals`, a key with no value is left out. An older Autopilot leaves out what it does not know.
- `tests/fixtures/status-json-full.json` is an answer with every key in it. Copy it to test your program. `tests/fixtures/status-json-v1.json` is the answer the oldest supported reader knows.
- `a.b` is the key `b` in `a`, and `a[].b` the key `b` in each item of the list `a`.

A change that adds a key adds its line here and the key to the full fixture. `tests/test_status_for_programs.py` fails until both are there.

## Added since version 1

- `day.reached` (0.7.117): when it is `true`, say that Autopilot picks up nothing more by itself until `day.ends_at`; what is under way goes on, and `autopilot start` still starts a ticket.
- `day.token_ceiling` (0.7.117): show it beside `day.used`, as the Day ceiling in force today, which the owner may have raised for this day only.
- `day.waiting` (0.7.117): show these as the ready tickets that wait for the day to end, in the order they will be taken; it is empty when none does.
- `tickets[].questions` (0.7.116): offer one button for each, in this order, instead of the one of `question`, which is the first of them; without it there is only `question`.
- `tickets[].questions[].label` (0.7.116): show it on the button.
- `tickets[].questions[].mark` (0.7.116): give the one of the button that was tapped to `autopilot answer --question`, together with the ticket.
- `tickets[].questions[].means` (0.7.116): show it beside the button, as what the tap does and does not do.
- `tickets[].questions[].verb` (0.7.116): what the answer does, `clear` or `raise`; you need not pass it on.
- `tickets[].warned` (0.7.115): when it is `true`, the run was told in its window that most of `cap.tokens` is used; it asks nothing of the owner, so show it beside `cap` or not at all.
- `tickets[].cap` (0.7.114): show it beside `usage`, as the most this run may use before it waits on the owner; without it the run has no Run cap.
- `tickets[].cap.from` (0.7.114): say whose number it is: `owner` (the config), `extended` (the owner's, for this ticket), `kind` or `repo` (computed from finished runs of the same kind, or of the whole repo).
- `tickets[].cap.hours` (0.7.114): compare `usage.seconds` with it; it is left out when there is no hours cap.
- `tickets[].cap.tokens` (0.7.114): compare `usage.tokens` with it; it is left out when there is no token cap.
- `day` (0.7.113): show the day's use; it is there only when the owner set a Day ceiling and a pass has counted since.
- `day.ends_at` (0.7.113): show it as when the day ends and the count begins again at 0.
- `day.uncounted_runs` (0.7.113): when it is not 0, say that this many runs of the day could not be counted, so `used` is too low.
- `day.used` (0.7.113): show it as the tokens of the day, those of the runs and of the Verifier's reviews together.
- `day.used_by_reviews` (0.7.113): show it as the part of `used` that the Verifier's own reviews took.
- `looping` (0.7.109): when it is `false`, tell the owner once that nothing moves until they start `autopilot run`.
- `requests[].waits_for_loop` (0.7.109): when it is `true`, say that this request waits for the owner to start a loop.
- `tickets[].command` (0.7.109): show it as the line the owner runs in their own terminal, in the ticket's repo, and never run it yourself.
- `tickets[].evidence` (0.7.109): show it apart from the sentence, as the last line of the log.
- `tickets[].happened` (0.7.109): show it as the sentence on what happened, and `detail` when it is not there.
- `tickets[].question.means` (0.7.109): show it beside the button, as what the tap does and does not do.
- `tickets[].verifying` (0.7.109): while it is there, say that the claim is being verified, whatever `status` says.
- `tickets[].verifying.since` (0.7.109): show since when.
- `tickets[].blocking_question.choices[].means` (0.7.107): show it beside the choice, as what follows from it.
- `tickets[].blocking_question` (0.7.106): ask the owner this question; there is no `question` beside it, because one tap cannot answer it.
- `tickets[].blocking_question.choices` (0.7.106): offer these in this order, and give the number of the chosen one, from 1, to `autopilot answer --choice`.
- `tickets[].blocking_question.choices[].owner_said` (0.7.106): show it as where the owner said this before, with their words.
- `tickets[].blocking_question.choices[].text` (0.7.106): show it as the choice.
- `tickets[].blocking_question.id` (0.7.106): `forward-port` takes one of its choices, and any other question takes the owner's words too.
- `tickets[].blocking_question.mark` (0.7.106): give it to `autopilot answer --question`, together with the ticket.
- `tickets[].blocking_question.text` (0.7.106): show it as the question.
- `tickets[].gate` (0.7.95): `waiting` asks the owner for go, redirect or stop on the Diagnosis, and `answered` means that they gave it.
- `tickets[].gate_mark` (0.7.95): give it to `autopilot answer --question` beside `--gate`; without it the gate cannot be answered from your program now.
- `tickets[].result` (0.7.95): read the JSON file at this path for what the investigation found, and no other file of the run.

## Version 1

The keys of `tests/fixtures/status-json-v1.json`, which every supported reader knows.

- `requests` (0.7.89): the tickets somebody asked for that no pass has taken yet; without it there are none.
- `requests[].asked_at` (0.7.89): show when it was asked for.
- `requests[].id` (0.7.89): match it with the ticket you asked for.
- `requests[].waits_for` (0.7.89): say why the last pass left it, and without it that no pass has looked yet.
- `refusals` (0.7.87): the tickets that were not picked up.
- `refusals[].id` (0.7.87): match it with the ticket you asked for.
- `refusals[].reasons` (0.7.87): tell whoever asked why it did not start.
- `tickets` (0.7.87): every ticket the Autopilot has, to compare with what you saw last.
- `tickets[].detail` (0.7.87): show it as the last notice, and the reason of a ticket that is blocked, failed or lost.
- `tickets[].id` (0.7.87): name the ticket by it, in every command too.
- `tickets[].pr` (0.7.87): link to the pull request.
- `tickets[].question` (0.7.87): offer the owner one button; without it no single tap answers the ticket.
- `tickets[].question.label` (0.7.87): show it on the button.
- `tickets[].question.mark` (0.7.87): give it to `autopilot answer --question`, together with the ticket, because two tickets can have the same mark.
- `tickets[].question.verb` (0.7.87): what the answer does; you need not pass it on.
- `tickets[].repo` (0.7.87): say which repo the ticket and its `command` belong to.
- `tickets[].status` (0.7.87): go by it for where the ticket stands, and show one you do not know as it is.
- `tickets[].title` (0.7.87): show it beside the id.
- `tickets[].usage` (0.7.87): what the run has used so far.
- `tickets[].usage.seconds` (0.7.87): show it as the time the run was seen working.
- `tickets[].usage.tokens` (0.7.87): show it when it is there; it is left out when they could not be counted.
- `tickets[].verdict` (0.7.87): show how an investigation ended, but go by `status` for whether it did.
- `version` (0.7.87): stop and say so when it is not one you know.

# 05 — Autopilot's own tests fail when its status grows without a note for the programs that read it

Status: done
Type: task

Read `../spec.md` first. This ticket is built in the **Autopilot repo**, not here, and on its own:
it waits for no other ticket. Ticket 03 then copies the fixture this one makes.

## The problem

The pack reads `autopilot status --json`. Autopilot only adds keys, so a pull never breaks the pack,
but nothing says when a key was added that the pack does not show yet. After live trial 1 the pack
was three tickets behind the status before anybody noticed.

## What to build, in the Autopilot repo

- **One fixture of everything the status can say**: `tests/fixtures/status-json-full.json`, a
  `status --json` answer in which every key the code can emit is present at least once (tickets in
  each state, a `question`, a `blocking_question` with choices, `verifying`, `requests`,
  `refusals`, `looping`, the keys of an investigation and its gate). It is made from fake state in a
  temporary `HARNESS_HOME`, never from the real one. `tests/fixtures/status-json-v1.json` stays as
  it is: it is what the oldest supported reader sees.
- **A list for the programs that read it**: `docs/status-for-programs.md`. One line per key path,
  newest first, with the version that added it and one sentence on what a reader does with it. It
  starts with every key of the full fixture; the keys of version 1 are one block marked as such.
- **Two tests** that hold the three together:
  1. every key path the status code can emit is in the full fixture. The test builds the answer for
     the same fake state and compares the key paths, so a new key without a fixture update fails
     with: "the status has a key the fixture does not: add it to status-json-full.json and to
     docs/status-for-programs.md";
  2. every key path of the full fixture has a line in `docs/status-for-programs.md`, and no line
     names a key that is gone. Nothing may be gone: a key path of `status-json-v1.json` that is
     missing from the full fixture fails the test too.
- **One sentence where people look**: in `skills/autopilot/SKILL.md`, where `status --json` is
  described, that a program reads `docs/status-for-programs.md` for what was added since it was
  written. If that file is one whose change puts Reviewer scores out of date, say so in the bead's
  notes and leave the scoring to the overseer.

## Not part of this

No key is added, renamed or removed, and the version stays 1. Nothing here knows Roci by name
beyond "a program that reads the status, such as Roci's pack".

## Done when

- [x] Adding a key to the status in a scratch commit makes test 1 fail with that sentence; adding it to
  the fixture alone makes test 2 fail. Both tried, and written under `## Decided` in the ticket's
  copy in the Autopilot repo.
- [x] `python3 selftest.py --jobs 4` passes.

## Decided

- **Both tries were made**, in a scratch clone of the finished branch. With `"scratch": "x"` added to a ticket in
  `status_json`, `test_every_key_of_the_status_is_in_the_full_fixture` fails on `tickets[].scratch` with "the status has a
  key the fixture does not: add it to status-json-full.json and to docs/status-for-programs.md". With the key in the
  fixture alone that test passes, and `test_every_key_of_the_full_fixture_has_a_line_and_none_is_gone` fails on
  `tickets[].scratch`. With a line in the list too, both pass. Also tried: `title` taken out of the code, the fixture and
  the list together fails as a key of version 1 that is gone, and a line for a key that does not exist fails.
- **A key path is written as `tickets[].question.mark`**: a dot for a key in a key, `[]` for each item of a list. A key that
  holds others (`tickets[].question`) has a line of its own.
- **Keys are compared, not values.** A reworded sentence in `means` is no new key, and it does not make a program's copy
  wrong. The time in `verifying` and the path in `result` differ per run anyway.
- **Test 1 compares both ways**, which the ticket does not ask: a key in the fixture that the status no longer has fails too,
  so a key that goes from the code alone is seen. It also checks that the fixture has a ticket in each state.
- **The list keeps its order by test**: newest version first, and the block of version 1 has exactly the keys of
  `status-json-v1.json`. Each line there has the version that added it too: 0.7.87, and 0.7.89 for `requests`.
- **"Version 1" in the list is that fixture, not the field `version`**, which is 1 for every key so far. `gate`, `gate_mark`
  and `result` came in 0.7.95, before the fixture was written by 0.7.108, and are not in it, so they are above the block.
- **The fixture was written by the fake state of test 1**, in a temporary `HARNESS_HOME`. Two values were replaced: the
  temporary folder by `/repos/ios`, and the time in `verifying`.
- **The sentence in `skills/autopilot/SKILL.md`** puts no Reviewer scores out of date. It does need a new plugin version,
  0.7.111. The comment of `status_json` says where a new field goes too.
- No key was added, renamed or removed, and `version` stays 1.
- **The full suite**: 2205 tests, OK, on macOS with 4 jobs. No test had to be run again by itself.

## Known limits

- **Test 1 sees a new key only in a state it builds.** A key that shows in a state of its own, which the fake state does not
  have, passes unseen until somebody adds that state. The comment of `status_json` and the test's docstring say to.
- **The keys inside the file that `result` names are not in the list.** They are no part of the status. The skill describes them.
- **The fixture's values can grow old**, as only its keys are compared.

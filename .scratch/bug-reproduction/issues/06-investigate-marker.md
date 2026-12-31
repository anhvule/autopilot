# 06: A ticket marked for an investigation is not started as an ordinary build

**What to build:** The open decision of ticket 01 ("A ready ticket may start as an ordinary build first"), which the owner has now decided: a marker in the ticket closes it.

Today the loop picks up any ready ticket of the owner by itself. A bug ticket that another program (Roci) creates, makes ready and then asks for with `autopilot start <T> --investigate --evidence <dir>` can be taken by a pass in between, as an unattended build. `start --investigate` then exits 1 and the build goes on.

- A line in the ticket's last `Owner's notes` block marks it for an investigation. Choose the key and value so that they fit the notes that exist (`agent: ready`, `repo: …`), and document them where the Ready marker is documented.
- A ready ticket with that marker is never started by a pass as an ordinary build. It waits until `autopilot start <T> --investigate --evidence <dir>` asks for it; from then on everything is as ticket 01 built it.
- While it waits it is no refusal and gives the owner no notice: it is expected. `autopilot run --dry-run` names it and says what it waits for. Settle what `status --json` shows for it within "the interface only grows": no new version, no key a reader would trip on; showing nothing is fine.
- `autopilot start <T>` without `--investigate` on a marked ticket is refused with a reason that names the marker. `start --investigate` on a ticket without the marker works as today.
- A ticket without the marker behaves exactly as before, in every path.
- The marker is the owner's word like the Ready marker: it is read from the same block, under the same "last edit by the owner" check.

**Blocked by:** 01

**Status:** done

- [x] A pass leaves a ready, marked ticket alone, with and without free caps, and tells nobody
- [x] `start --investigate --evidence` on it starts the investigation, and a later pass keeps it one
- [x] `start` without `--investigate` on it is refused and names the marker
- [x] A ticket without the marker: every existing test passes unchanged
- [x] `status --json` keeps its version, and a reader that does not know the marker sees nothing it cannot read
- [x] The docs that describe the Ready marker and "An investigation from a program" say what the marker is and that the caller writes it when it creates the ticket
- [x] `python3 selftest.py` is green

## Decided

- **The marker** is the line `- kind: investigate`, in the last `Owner's notes` block beside `- agent: ready`. `kind` is the name a run's state already has for it (`kind = "investigate"`), and the notes had no such key. `trigger.investigates(notes)` reads it, from the notes `trigger.check` gives back.
- **The owner's word.** It is one more line of the block the Ready marker is in, so the same check covers it: a description that somebody else edited last is refused as before, with the marker or without, and the marker is never looked at. An older notes block does not count.
- **A pass holds it.** A ready, marked ticket that has no kept evidence is left alone, before the caps are looked at: a full cap would otherwise be told to the owner. Nothing is written for it: no Ledger entry, no refusal, no line in `events.log`, no notice. The pass prints one line, `ABC-1 is marked `kind: investigate` and waits for `autopilot start ABC-1 --investigate --evidence <dir>``, and `run --dry-run` prints the same.
- **What ends the wait** is the evidence `start --investigate --evidence` keeps. That is how ticket 01 already knows an investigation, so from then on nothing differs: a pass takes it, also after a refusal, and a full cap keeps the request.
- **`status --json`** shows nothing for a ticket that waits, and `version` stays 1. It is in none of `tickets`, `requests` and `refusals`.
- **A plain `start`** on it exits 1: `will not start [kind-is-investigate]: its Owner's notes say `kind: investigate`, so ask with `autopilot start ABC-1 --investigate --evidence <dir>``. No request is left.
- **A plain request made before the ticket was marked** ends at the next pass with `kind-is-investigate` in `refusals`, and the owner is told once, as for any request that fails a check. After that the ticket waits in silence.
- **The check order is kept.** A marked ticket that is not ready is refused with its reason as any other. One that has work already (a run folder, a branch, a PR or a window) is adopted as before: that starts nothing.
- **The reason** has the shape of `marker-is-hold` and `state-is-triage`: what the ticket says, which is why it does not start.

## What differs

- **Any other value of `kind` is refused**, as `kind-is-<value>`, in a pass, by `start` and by `start --investigate`, and the owner is told once. The ticket did not ask for this. Without it a misspelt marker (`investigat`, `Investigate`) would send the Incident to an unattended build, which is what this ticket closes. `agent` is strict in the same way. No ticket in the tests or docs has a `kind` note, so "a ticket without the marker behaves as before" holds for every ticket without a `kind` line. If the owner wants an unknown value ignored, it is one line in `trigger.check`.
- **A plain `start` is refused only while no evidence is kept.** After `start --investigate` has left its evidence, a plain `start` asks as before and the run is an investigation ("from then on everything is as ticket 01 built it"). It can never become an ordinary build.
- `trigger.py check` prints `kind=investigate` in its `OK` line, beside `repo=` and `mc=`.

## Shown by

- `Marked` in `autopilot/selftest.py`, 12 tests on a real repo and the real harness with a fake terminal and tracker, and `InvestigateMarker` in `tests/test_trigger.py`, 7 tests.
- They were committed first, and failed on the missing behaviour. Five of `Marked` passed already: they say that what ticket 01 built still holds for a marked ticket.
- No existing test was changed.
- Each safety was taken out once in a copy, 11 in all, and a test failed for each.
- The docs: `skills/autopilot/SKILL.md` ("An investigation from a program" has "The marker"), `CONTEXT.md` (Investigate marker, Request), the docstring of `trigger.py`, `docs/REPO_OVERVIEW.md` 4.3, and the spec's open decision.
- The full suite: 2033 tests, OK, on macOS, with 4 jobs. No test had to be run again by itself. Version 0.7.100.

## Known limits

- **Roci has to write the line.** The home's workflow that creates the bug ticket writes `- kind: investigate` with the notes block. That is work in the home. A ticket without the line still has the gap of ticket 01.
- **A reader cannot see that a ticket waits.** `status --json` has nothing on it, so "waits for `start --investigate`" and "the Autopilot never saw it" look the same. Whoever wrote the marker knows. Only `run --dry-run` and the loop's own output name it.
- **An old refusal stays** in `refusals` while the ticket waits, as for any ticket whose reason no longer holds. A pickup clears it.
- **Taking the marker out is the owner's word too.** The ticket is then an ordinary ready ticket and the next pass builds it, unless evidence is kept.
- **A marker added to a ticket the Autopilot already has** changes nothing: that run goes on as what it is.
- `agent-harness-blueprint.md` 7.1 still shows the notes block without `kind`. It is the document the harness was distilled from and still says Linear, so it was left.
- The value is read as written: `Investigate` is refused as `kind-is-Investigate`, as `agent: Ready` is refused.
- No live run was made: no real agent, Jira or Roci.

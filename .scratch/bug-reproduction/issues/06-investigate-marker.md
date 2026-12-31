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

**Status:** needs-triage

- [ ] A pass leaves a ready, marked ticket alone, with and without free caps, and tells nobody
- [ ] `start --investigate --evidence` on it starts the investigation, and a later pass keeps it one
- [ ] `start` without `--investigate` on it is refused and names the marker
- [ ] A ticket without the marker: every existing test passes unchanged
- [ ] `status --json` keeps its version, and a reader that does not know the marker sees nothing it cannot read
- [ ] The docs that describe the Ready marker and "An investigation from a program" say what the marker is and that the caller writes it when it creates the ticket
- [ ] `python3 selftest.py` is green

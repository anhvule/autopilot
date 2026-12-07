# 13: Owner device result updates the PR

**What to build:** Gaps G18 and T15 (plan Q18). A4's real-phone steps lived only in `handoff.md`, and nothing recorded the owner's result. Add `harness owner <T> device-result <item> pass|fail --note "…"`. It records the result on the device item, separately from the companion proof from ticket 06. It regenerates the PR body's Proof section and updates the PR through `harness pr`'s path. A `fail` also records a `change-request` owner event, so it feeds the grade and ticket 17. `done` and `task-status` list delivered runs that still owe a device result.

**Blocked by:** 06 (device items carry companions; same `done` gate), 12 (the PR update goes through the fixed body-file path).

**Status:** done

`harness owner <T> device-result <item> pass|fail --note "…"` appends to `device-results.jsonl` in the run folder, apart from `proofs.jsonl` and the companion rows. On a live run with a PR it rewrites the item's `## Proof` line and updates the PR through `cmd_pr`. A `fail` needs a note and also writes a `change-request` event. `done` ends with an OWED line, and `harness task-status` lists delivered or cleaned runs still owing a result. The version is `0.7.12`.

- [x] `device-result A4 pass` records the result and, with a fake `gh`, updates the PR body's Proof line
- [x] `device-result A4 fail` also writes a `change-request` event and regrades
- [x] `task-status` lists a run with a device result still owed
- [x] An item that is not a `device` item is refused
- [x] **Device result** is in CONTEXT.md
- [x] `python3 selftest.py` passes

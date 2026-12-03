# 04: Contract diff gates done; declared breaks

**What to build:** Gap analysis D2, second half; closes roadmap capability 1. On a repo with OpenAPI configured, `harness done` requires a contract diff stamped with the final build. It fails on any breaking entry that is not a **declared break**: a line the ticket contract lists under `## Breaking changes`. A declared break missing from the diff is a warning. The handoff must list every declared break. The "declared in the contract, listed in the handoff" check is built so ticket 08 can reuse it for removed tests. The ticket contract reference documents the new section.

**Blocked by:** 03 (Contract diff sees fields, types and enums).

**Status:** ready-for-agent

- [ ] No contract diff for the final build → `done` fails and names the command to run
- [ ] An undeclared breaking entry → `done` fails and names it
- [ ] Every breaking entry declared and listed in the handoff → the gate passes
- [ ] A declared break the handoff leaves out → `done` fails
- [ ] A declared break missing from the diff → warning only
- [ ] A repo with no OpenAPI configured → the gate is skipped and says so
- [ ] Tested through `harness done` on the `Repo` fixture (test point B)
- [ ] `python3 selftest.py` passes

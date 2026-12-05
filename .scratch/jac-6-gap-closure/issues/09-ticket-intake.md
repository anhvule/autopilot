# 09: `autopilot ticket` writes the contract; init copies it

**What to build:** Gaps G8 and G10, with G9 as a ride-along (plan Q14, Q20). JAC-6 needed a hand-written script to read one Linear issue. Its contract kept Linear's code fence and backticks and got a second `## Goal` heading. `state.yaml` then pointed at a temporary scratchpad path.

1. `autopilot ticket <ID> --contract <file>` reads one issue by id with the existing `Linear` client and writes the contract text.
2. `contract_text` strips a code fence or backticks wrapping the whole title or description. It keeps an existing `## Acceptance` (or other `##`) structure, and adds `## Goal` only when the description has no headings.
3. `harness init --contract <file>` copies the file to `<task>/contract.md` and records that path in `state.yaml`, never the source path.

**Blocked by:** None.

**Status:** ready-for-agent

- [ ] `autopilot ticket` with a fake Linear response writes the expected contract file
- [ ] A fixture with a fenced description and a backticked title comes out clean
- [ ] A description with its own `## Acceptance` gets no extra `## Goal`
- [ ] After `harness init --contract /tmp/x.md`, `state.yaml` points into the run folder, and deleting the source changes nothing
- [ ] `python3 selftest.py` passes

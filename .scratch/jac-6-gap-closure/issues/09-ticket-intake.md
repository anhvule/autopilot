# 09: `autopilot ticket` writes the contract; init copies it

**What to build:** Gaps G8 and G10, with G9 as a ride-along (plan Q14, Q20). JAC-6 needed a hand-written script to read one Linear issue. Its contract kept Linear's code fence and backticks and got a second `## Goal` heading. `state.yaml` then pointed at a temporary scratchpad path.

1. `autopilot ticket <ID> --contract <file>` reads one issue by id with the existing `Linear` client and writes the contract text.
2. `contract_text` strips a code fence or backticks wrapping the whole title or description. It keeps an existing `## Acceptance` (or other `##`) structure, and adds `## Goal` only when the description has no headings.
3. `harness init --contract <file>` copies the file to `<task>/contract.md` and records that path in `state.yaml`, never the source path.

**Blocked by:** None.

**Status:** done

`autopilot ticket <ID> --contract <file>` reads that issue from Linear and writes the contract. A code fence or backticks wrapping the whole title or description is removed. A description that already has headings is kept; `## Goal` is added only when it has none. `harness init --contract` copies the file to `task/<T>/contract.md` and records that path. The version is `0.7.8`.

- [x] `autopilot ticket` with a fake Linear response writes the expected contract file
- [x] A fixture with a fenced description and a backticked title comes out clean
- [x] A description with its own `## Acceptance` gets no extra `## Goal`
- [x] After `harness init --contract /tmp/x.md`, `state.yaml` points into the run folder, and deleting the source changes nothing
- [x] `python3 selftest.py` passes — Linux Python 3.12: 618 passed, 11 failed. The 11 are `test_entry_launcher`, which stop in setUp because this machine has no Python older than 3.11 (ticket 01). The new ticket-intake tests passed.

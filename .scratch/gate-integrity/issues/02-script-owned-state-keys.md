# 02: Script owned state keys

**What to build:** A run can no longer set its own status, Lane, review, round or waiting keys. `state --set` refuses a Script-owned key and names the command that owns it. Stories 4–5.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] One list of Script-owned keys, with prefixes for the dynamic blocked-item and known-red keys
- [ ] `state --set status=delivered`, `lane=quick`, `review_extra=1` and a waiting key each exit 1 and name the owning command
- [ ] Keys not on the list still set
- [ ] The harness's own commands still write those keys
- [ ] The build skill and run-files reference list which keys a run may set
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

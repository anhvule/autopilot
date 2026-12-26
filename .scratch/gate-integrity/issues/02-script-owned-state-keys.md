# 02: Script owned state keys

**What to build:** A run can no longer set its own status, Lane, review, round or waiting keys. `state --set` refuses a Script-owned key and names the command that owns it. Stories 4–5.

**Blocked by:** None (can start immediately)

**Status:** done

- [x] One list of Script-owned keys, with prefixes for the dynamic blocked-item and known-red keys
- [x] `state --set status=delivered`, `lane=quick`, `review_extra=1` and a waiting key each exit 1 and name the owning command
- [x] Keys not on the list still set
- [x] The harness's own commands still write those keys
- [x] The build skill and run-files reference list which keys a run may set
- [x] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

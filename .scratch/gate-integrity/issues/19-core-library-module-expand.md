# 19: Core library module expand

**What to build:** Prefactor, expand step. The helpers siblings reach through the entry-script handle move to one core library module, and the entry script re-exports them so nothing breaks. Story 52.

**Blocked by:** None (can start immediately)

**Status:** done

- [x] A core library module holds git, config, run, journal, time and failure types
- [x] The entry script re-exports every moved name; no sibling changes in this ticket
- [x] The interpreter re-exec preamble is one shared file used by all four entry scripts
- [x] No behaviour change; the suite passes unchanged
- [x] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

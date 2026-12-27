# 25: Adapters name their own gate files

**What to build:** An adapter names the files its done gates read, and the guard refuses a run's edits to them, as it does for the core's gate files. Today a run can write `reports/design.json` with `"verdict": "MATCH"` by hand, and `done` takes it. The Verifier only lists that review as Run-attested. The same goes for `verify/contract/breaking.txt` and `build.txt`: the Verifier takes the contract diff again itself, so there it only means a fallible run hears about the break late. Story 38.

The owner kept this out of 21, on 2026-12-27, because 21 had to leave every answer of the guard as it was.

**Blocked by:** 21

**Status:** ready-for-agent

- [ ] The adapter protocol has a hook for an adapter's gate files, each with what writes it
- [ ] The guard refuses an edit or a shell write to one, and names the command to use
- [ ] The harness's own commands still write them, and a run can still read them
- [ ] The newly refused calls are listed in the PR
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

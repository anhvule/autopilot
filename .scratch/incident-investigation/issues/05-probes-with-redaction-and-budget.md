# 05: Probes with redaction and a budget

**What to build:** Phase 0 reads production only through Probes declared in config: `harness probe <T> <name> "<query>"` runs a script that holds its own key, scrubs its output, saves it as evidence in the run folder and journals the call. Phase 0 has a cap on probe calls and tokens; reaching it ends the run as `cannot-reproduce` and tells the owner.

**Blocked by:** 02, 03

**Status:** ready-for-agent

- [ ] Probes are declared in an optional config table mapping a name to a command with a `{query}` slot; an unknown name is a usage error
- [ ] Probe output is scrubbed before it is written, and secret-shaped values never reach disk
- [ ] Every call is journaled and counted; the count and token budget come from optional config with defaults (15 probes, about 150k tokens)
- [ ] Reaching the cap ends phase 0 with Verdict `cannot-reproduce`, keeps the Diagnosis so far, and says the cap was hit
- [ ] The guard refuses raw production calls in phase 0, so probes are the only way out
- [ ] The PR body and handoff describe evidence and never paste raw probe output
- [ ] Selftests use a fake probe; `python3 selftest.py` is green

# 05: Probes with redaction and a budget

**What to build:** Phase 0 reads production only through Probes declared in config: `harness probe <T> <name> "<query>"` runs a script that holds its own key, scrubs its output, saves it as evidence in the run folder and journals the call. Phase 0 has a cap on probe calls and tokens; reaching it ends the run as `cannot-reproduce` and tells the owner.

**Blocked by:** 02, 03

**Status:** done

`harness probe` lives in `skills/build/scripts/probes.py`. The command runs without a shell, so `{query}` stays one argument. The cap triggers on the first call past `max_probes` or `token_budget`; the budget is estimated from saved output (4 characters per token), not the session's own tokens. Scrubbing matches secret shapes plus secret-named env vars and root secret files, so an unlabelled opaque value can slip through. The guard works from a list of clients and MCP names: a script file that opens its own connection is not seen, and it applies to every session in the repo while a run is in phase 0. `harness-init` offers and adapter defaults are left to 08. The version is `0.7.23`.

- [x] Probes are declared in an optional config table mapping a name to a command with a `{query}` slot; an unknown name is a usage error
- [x] Probe output is scrubbed before it is written, and secret-shaped values never reach disk
- [x] Every call is journaled and counted; the count and token budget come from optional config with defaults (15 probes, about 150k tokens)
- [x] Reaching the cap ends phase 0 with Verdict `cannot-reproduce`, keeps the Diagnosis so far, and says the cap was hit
- [x] The guard refuses raw production calls in phase 0, so probes are the only way out
- [x] The PR body and handoff describe evidence and never paste raw probe output
- [x] Selftests use a fake probe; `python3 selftest.py` is green

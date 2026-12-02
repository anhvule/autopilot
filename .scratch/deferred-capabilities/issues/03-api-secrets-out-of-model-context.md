# 03: API secrets stay out of model context

**What to build:** On API runs, secrets are copied or sourced by script only. The model never reads the secrets file into context. The existing secrets deny-list continues to block Read/Edit of `.env*` and secrets paths so policy stays in one place.

**Blocked by:** 02 (API adapter opt-in with per-run port-ledgered server).

**Status:** done

- [x] Secrets are available to the run only via script copy/source
- [x] The model path never needs to read the secrets file
- [x] Existing deny-list still blocks Read/Edit of secrets paths on API runs
- [x] Selftests prove secrets-no-read on fakes
- [x] `python3 selftest.py` passes

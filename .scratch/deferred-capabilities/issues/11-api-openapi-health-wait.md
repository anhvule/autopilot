# 11: API OpenAPI health wait on server start

**What to build:** On API `server start`, after the process binds its port, poll `GET` the run's OpenAPI path (`[api] openapi`, default `/openapi.json`) on `127.0.0.1:{port}` until a 2xx response (or timeout). Send the same script-side Bearer as contract-diff when `[api] redact_env` has a set value. Health failure kills the process and exits non-zero; `.harness-port` is written only after a healthy response. An already-running start reuses the server only when that health check still passes; otherwise it restarts. Not e2e DB seed, not relocating the server log to `.harness-dev.log`.

**Blocked by:** 10 (API secrets-cmp warn on server start).

**Status:** done

- [x] `server start` waits for a 2xx from `GET {openapi}` after the port is listening
- [x] Bearer from the first set `[api] redact_env` value is sent for the health probe (script-side only)
- [x] Health timeout/failure aborts start: no live server pid, no `.harness-port`
- [x] `.harness-port` is written only after health succeeds
- [x] Already-running start reuses when healthy; unhealthy live pid is restarted
- [x] Custom `[api] openapi` path is honored
- [x] Selftests cover delay-then-ready, hard fail, auth probe, already-healthy reuse, unhealthy restart
- [x] `python3 selftest.py` passes

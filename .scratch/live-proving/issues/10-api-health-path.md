# 10: An API repo without OpenAPI can start its run server

**What to build:** `harness api server start` waits until `GET [api] openapi` answers 2xx, by default `/openapi.json`. A repo that serves no OpenAPI never answers there, so its server is killed and the start fails. Setting `[api] openapi = "/health"` is no way out: an explicit `openapi` says the repo has a contract, and then `done` asks for a contract diff that `/health` cannot give.

`cosmos-transit-backend` is such a repo. It answers on `/health` and has no OpenAPI. This was found on 2026-12-29 by reading the code during setup (ticket 04), before Live trial 1, which needs that server for its Proofs.

Add `[api] health`: the path that says the server is ready. Empty, the default, means the OpenAPI path, as now. It says nothing about a contract.

**Blocked by:** None.

**Status:** ready-for-agent

- [ ] With `[api] health = "/health"`, `server start` succeeds on a server that answers 2xx there and 404 on `/openapi.json`
- [ ] An already running server is reused, or started again, by the same path
- [ ] The Verifier's own servers wait on the same path
- [ ] `[api] health` alone does not make the repo look as if it has an OpenAPI contract: `done` and the Verifier skip the contract diff as they do now
- [ ] With `health` and `openapi` both set, readiness uses `health` and the contract diff uses `openapi`
- [ ] Without `health`, nothing changes
- [ ] A failed start names the address that was asked, and says that `[api] health` sets it
- [ ] `skills/build/references/api.md` describes the setting
- [ ] Selftests cover each of these; `python3 selftest.py` passes; plugin version bumped

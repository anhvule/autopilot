# 10: An API repo without OpenAPI can start its run server

**What to build:** `harness api server start` waits until `GET [api] openapi` answers 2xx, by default `/openapi.json`. A repo that serves no OpenAPI never answers there, so its server is killed and the start fails. Setting `[api] openapi = "/health"` is no way out: an explicit `openapi` says the repo has a contract, and then `done` asks for a contract diff that `/health` cannot give.

`cosmos-transit-backend` is such a repo. It answers on `/health` and has no OpenAPI. This was found on 2026-12-29 by reading the code during setup (ticket 04), before Live trial 1, which needs that server for its Proofs.

Add `[api] health`: the path that says the server is ready. Empty, the default, means the OpenAPI path, as now. It says nothing about a contract.

**Blocked by:** None.

**Status:** done

- [x] With `[api] health = "/health"`, `server start` succeeds on a server that answers 2xx there and 404 on `/openapi.json`
- [x] An already running server is reused, or started again, by the same path
- [x] The Verifier's own servers wait on the same path
- [x] `[api] health` alone does not make the repo look as if it has an OpenAPI contract: `done` and the Verifier skip the contract diff as they do now
- [x] With `health` and `openapi` both set, readiness uses `health` and the contract diff uses `openapi`
- [x] Without `health`, nothing changes
- [x] A failed start names the address that was asked, and says that `[api] health` sets it
- [x] `skills/build/references/api.md` describes the setting
- [x] Selftests cover each of these; `python3 selftest.py` passes; plugin version bumped

## Decided

- `ready_path` in `adapters/api.py` picks the path: `[api] health`, else the OpenAPI path. The boot, the reuse of a running server and the Verifier's servers all go through `start_server`, so they ask the same one. `openapi_configured` and the contract diff do not look at `health`.
- `probe_openapi` and `wait_openapi_health` are now `probe_ready` and `wait_ready`, because they check readiness only.
- The bearer header is sent to the health path, a redirect is handled and 2xx means ready, all as before.

## What differs

- "Without `health`, nothing changes" holds for what is asked and what counts as ready. The text of a failed start does change: `api health check failed on http://127.0.0.1:<port>/openapi.json (`[api] health` sets the path) → <log>`. It said "api OpenAPI health check failed" before.

## Shown by

- `test_api.HealthWait`: the start and the reuse with 404 on `/openapi.json`, a running server that no longer counts as ready, `health` before `openapi`, and the message with and without `health`. A `health` that is no text is asked as a path (`true` as `/True`). When that does not answer, or the path is not valid (a space in it), the start fails with that message and leaves no server running. The tests that were there show the default.
- `test_api.ContractDoneGate`: `health` alone leaves the contract diff skipped; with both set the diff reads `openapi`.
- `test_recheck.HealthPath`: the Verifier starts its servers on both trees and records no contract diff.
- The fake server has a new option, `--missing PATH`, which gives 404 there. Its default is as it was.

## Known limits

- The Verifier reads the config on the base, so `[api] health` has to be committed there before its servers use it.
- A server that never opens its port still fails with `did not come up on port`: no address was asked, so none is named.
- `cosmos-transit-backend` still has to set `health = "/health"` in its config (ticket 04). Tried on 2026-12-29 in a throwaway copy: without it the start fails and names the setting; with it the server starts, answers 200, is reused and stops.
- A redirect from the readiness path is followed, with the bearer header, also to another host. It was so before this ticket, and `api probe` refuses it. The repo's own local server would have to send it. Not changed here.

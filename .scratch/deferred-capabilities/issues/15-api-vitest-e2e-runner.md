# 15: API vitest e2e runner

**What to build:** `harness api e2e <T>` runs the deep-dive §8.3 e2e path in the worktree: select tags from the coverage map (`--path` / `--changed-since`, always `smoke`; optional `--include-tags` / `--include-upstream`), ensure the per-run server is up, run `[api] seed`, then invoke vitest (`[api] e2e` binary override, default `vitest`; config `[api] e2e_config`, default `e2e/vitest.config.ts`) with `--retry=1`, junit under `task/<T>/verify/e2e/`, and a `-t` filter for the selected tags. Sets `BASE_URL=http://127.0.0.1:{port}` for specs. Auth stays script-side via existing env / `[api] redact_env` (redacted in `api-e2e.log`). A pass that only succeeded after retry prints `FLAKE-PASS`. `--remote` is refused. Missing e2e config is a skip (exit 0). Optional `--spec` limits files. Not clearing `.harness-dev.log` on stop, not wip→specs promotion, not live upstream-probe calls.

**Blocked by:** 14 (API e2e coverage-map select + generate unmapped).

**Status:** done

- [x] `harness api e2e <T>` selects tags (smoke always) then ensure-dev + seed + vitest
- [x] Vitest gets `--retry=1`, junit under `task/<T>/verify/e2e/`, and a tag `-t` filter
- [x] `BASE_URL` points at the run's localhost port; auth redacted in `api-e2e.log`
- [x] `--remote` refused; missing e2e config is a skip; `--spec` / `--include-tags` / `--include-upstream` work
- [x] Pass-only-on-retry surfaces as `FLAKE-PASS`
- [x] Selftests cover the path with a fake vitest + fake server
- [x] `python3 selftest.py` passes

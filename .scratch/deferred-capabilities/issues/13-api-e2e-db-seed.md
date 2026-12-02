# 13: API e2e DB seed

**What to build:** Optional `[api] seed` runs an idempotent local DB seed command in the worktree (fixture keys only — never operator rows, never a remote seed/deploy). Standalone `harness api seed <T>`. Empty/missing seed is a no-op. A non-zero seed exits non-zero. `{port}` / `{inspector}` expand when present. Log → `task/<T>/logs/api-seed.log` (auth redacted). Does **not** run on `server start` (deep-dive §8.3: seed is the e2e path after ensure-dev). Not coverage-map generation, not a vitest e2e runner, not clearing `.harness-dev.log` on stop.

**Blocked by:** 12 (API server log to worktree `.harness-dev.log`).

**Status:** done

- [x] Optional `[api] seed` command runs in the worktree via `harness api seed <T>`
- [x] Empty/missing `[api] seed` is a no-op (exit 0, no log)
- [x] Non-zero seed exits non-zero
- [x] `{port}` / `{inspector}` expand in the seed command when present
- [x] Seed log redacts auth; values never appear in durable artifacts from this path
- [x] `server start` does not run seed (migrate/boot path unchanged)
- [x] Selftests cover standalone seed, noop, failure, expand, redaction, not-on-start
- [x] `python3 selftest.py` passes

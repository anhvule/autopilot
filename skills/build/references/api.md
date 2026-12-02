# API runs

Read this when `.harness/config.toml` says `adapter = "api"`. Below, `harness api …` means `python3 "<build skill>/scripts/harness.py" api …`.

## Per-run dev server

- Set `[api] server` to the command that boots this repo's local server. It **must** include `{port}` (filled from the port ledger). Optional `{inspector}` for a debugger/inspector listen port. Example: `pnpm dev --port {port}` or `node --inspect=127.0.0.1:{inspector} ./server.js --port {port}`.
- Start with `harness api server start <T>` before live prove/checks that need localhost. The adapter claims a **port pair** from `.harness/ports.ledger` (server ports from 8800, inspector ports from 9300), records `api_port` / `api_inspector`, boots the command (stdout/stderr append to the worktree `.harness-dev.log`), then waits for `GET` `[api] openapi` (default `/openapi.json`) to return 2xx on that port. Only after health succeeds does it record `api_pid` and write the worktree `.harness-port` as `port inspector pid` (removed on stop / SessionEnd shutdown). Health/bind failure kills the process, cites `.harness-dev.log`, and fails start. The health probe sends the same script-side Bearer as contract-diff when `[api] redact_env` has a set value.
- **Secrets drift:** after the pair is claimed (and before migrate/boot), each secrets file on `worktree.copy` is compared to the same path in main. A mismatch or missing side prints `WARN secrets differ from main: <file> (not auto-synced)` — file name only, never values, never an automatic resync, and start still continues. Matching files are silent. An already-running server skips this check.
- **Local DB migrations:** optional `[api] migrate` (example: `pnpm db:migrate`). Prefer an argv-safe command (same split rules as `[api] server`). On `server start`, after the port pair is claimed (and after the secrets-cmp warn) and before the server boots, the adapter runs that command in the worktree (idempotent local schema only — never a remote migrate/deploy). Log → `task/<T>/logs/api-migrate.log` (auth redacted). Empty/missing migrate is a no-op. An already-running server skips migrate. Non-zero migrate aborts start. Standalone: `harness api migrate <T>` (claims the pair so `{port}` / `{inspector}` expand when present).
- **E2E DB seed:** optional `[api] seed` (example: `sqlite3 local.db < e2e/seed.sql`). Idempotent local fixture rows only — never operator data, never a remote seed/deploy. Run with `harness api seed <T>` after the server is up (deep-dive e2e path; **not** on `server start`). Claims the port pair so `{port}` / `{inspector}` expand. Log → `task/<T>/logs/api-seed.log` (auth redacted). Empty/missing seed is a no-op. Non-zero seed exits non-zero.
- **E2E coverage map:** `harness api coverage-map <T>` loads `[api] coverage_map` (default `e2e/coverage-map.yaml`) from the worktree, selects tags for `--path` / `--changed-since` (default `origin/<repo.base>` when `--path` is omitted), always includes `smoke`, and lists unmapped `src/` / migration paths. Match lists use YAML flow form (`tags: [smoke]`, `match: [src/app.ts]`). `--generate` appends each unmapped path to the nearest area in that worktree map (creates the file when missing). Upstream areas still count as mapped, but their tags stay out unless `--include-upstream`. Missing map without `--generate` is a skip. Vitest e2e runner stays out of this slice.
- Parallel runs claim different pairs. A stop keeps the ledger binding so `server start` on resume always reclaims the same pair; the live process is reused only when OpenAPI health still passes, otherwise it is restarted. `/harness:build-cleanup` stops the server and releases the binding. Legacy ledger rows without an inspector column still load; the next claim fills inspector.
- Mid-run: `harness api server status <T>` / `harness api server stop <T>`.
- **Session ownership:** `server start` records the owner session (`--session`, else `HARNESS_API_SESSION` / `CLAUDE_SESSION_ID`) on the ledger row. The plugin SessionEnd hook runs `hooks/api_session_end.py`, which calls `harness api server shutdown` for that session only — every server that session started goes down; other sessions stay up; ledger bindings survive so resume reclaims the same pair. Servers started with no session id (and legacy rows with an empty session) are left alone with a WARN — stop them with `server stop <T>` or cleanup. `harness api server gc` reaps rows whose worktree root is gone (and stops orphaned pids).

## Localhost prove / checks + redacted auth

- Put `{port}` in `[commands] test` / prove `--cmd` so checks and acceptance hits go to `http://127.0.0.1:{port}/…` on this run’s server (not a shared default). `{inspector}` expands the same way when a command needs the paired inspector port.
- Auth material is scrubbed before it lands in `task/<T>/verify/` or check logs: `Authorization` / `Bearer` forms, plus any values from env vars listed in `[api] redact_env` (example: `redact_env = ["API_BEARER_TOKEN"]`). Prefer reading tokens from those env vars (or the script-copied secrets file) instead of pasting them into the command string.

## Detect and bootstrap

- `harness detect --adapter api` sets `stack = "api"` when OpenAPI/swagger files or common HTTP-framework markers are present; otherwise it falls back to the generic command guess.
- `harness bootstrap --adapter api` is enough to opt in.

## Secrets (copy/source by script only)

- Put the untracked secrets file (`.env`, `.dev.vars`, …) in the **main** checkout. Never `Read` or `cat` it — the guard deny-list blocks those tools in every repo, including API runs. Examples (`.env.example`) are not secrets. Names outside the built-in globs go in `[secrets] patterns`.
- Commit a `.gitignore` rule for each of those files on the base branch. `harness doctor` fails an API repo until that rule is on the base commit. A local `.git/info/exclude` entry is only a backstop so `git add` from a worktree does not stage the file.
- `harness bootstrap --adapter api` wires untracked root secret files (built-in globs plus `[secrets] patterns`) into `worktree.copy` when that list is empty, and appends them to `.git/info/exclude`. Pass `--copy .env` yourself to replace the list (`--copy` does not union). `harness init` then **copies** them into the run worktree by script. It does not print values.
- `harness doctor` fails when a root secret file is missing from `worktree.copy`.
- Scripts that need values source the copied file internally (or inherit env from the server command).
- If you change the main checkout's secrets after init, `server start` warns that the worktree copy differs — fix it yourself with an allowed `cp` (never Read/cat). The adapter will not overwrite either side.

## OpenAPI contract-diff

- Start the run’s server, then run `harness api contract-diff <T> --base <url-or-path>` (or set `[api] contract_base`). Head is fetched from `http://127.0.0.1:{port}{openapi}` (default path `/openapi.json`; override with `[api] openapi`). If `[api] redact_env` lists a bearer env var, the first set value is sent as `Authorization` for that fetch (never written into contract artifacts).
- `--generated` loads base **JSON** OpenAPI (`openapi.json` or `swagger.json`) from `--base-ref` (default `origin/<repo.base>`). YAML is out of this slice. Do not pass `--base` and `--generated` together; `--base-ref` requires `--generated` or `--attribute`.
- Writes `task/<T>/verify/contract/{base,head}.json`, `breaking.txt`, and `changelog.txt`. Exit `1` when anything is breaking (removed path/method/response). Compatible additions exit `0`.
- **Prod-vs-main attribution:** production often lags main. Pass `--attribute` with `--base` (prod URL/file). The adapter also diffs against `--generated` from `--base-ref` and keeps only findings present in **both**. Prod-only drift goes to `notes.txt` (also written under `--attribute`) and does not fail the command. A finding that appears only vs the generated base (already absent from prod) is dropped — it is not a release break and is not listed in Notes. Exit `1` only for attributed breaks. Does not boot a throwaway worktree to dump OpenAPI from the base branch live.

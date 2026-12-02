# API runs

Read this when `.harness/config.toml` says `adapter = "api"`. Below, `harness api …` means `python3 "<build skill>/scripts/harness.py" api …`.

## Per-run dev server

- Set `[api] server` to the command that boots this repo's local server. It **must** include `{port}` (filled from the port ledger). Example: `pnpm dev --port {port}`.
- Start with `harness api server start <T>` before live prove/checks that need localhost. The adapter claims a port from `.harness/ports.ledger` (from 8800 up), boots the command, and records `api_port` / `api_pid` on the run.
- Parallel runs claim different ports. A stop keeps the ledger binding so `server start` on resume reclaims the same port. `/harness:build-cleanup` stops the server and releases the binding.
- Mid-run: `harness api server status <T>` / `harness api server stop <T>`. Full SessionEnd multi-server GC is out of scope for this adapter slice.

## Localhost prove / checks + redacted auth

- Put `{port}` in `[commands] test` / prove `--cmd` so checks and acceptance hits go to `http://127.0.0.1:{port}/…` on this run’s server (not a shared default).
- Auth material is scrubbed before it lands in `task/<T>/verify/` or check logs: `Authorization` / `Bearer` forms, plus any values from env vars listed in `[api] redact_env` (example: `redact_env = ["API_BEARER_TOKEN"]`). Prefer reading tokens from those env vars (or the script-copied secrets file) instead of pasting them into the command string.

## Detect and bootstrap

- `harness detect --adapter api` sets `stack = "api"` when OpenAPI/swagger files or common HTTP-framework markers are present; otherwise it falls back to the generic command guess.
- `harness bootstrap --adapter api` is enough to opt in.

## Secrets (copy/source by script only)

- Put the untracked secrets file (`.env`, `.dev.vars`, …) in the **main** checkout. Never `Read` or `cat` it — the guard deny-list blocks those tools in every repo, including API runs. Examples (`.env.example`) are not secrets.
- `harness bootstrap --adapter api` wires root secret files into `worktree.copy` when that list is empty (or pass `--copy .env` yourself). `harness init` then **copies** them into the run worktree by script. It does not print values.
- `harness doctor` fails an API repo when a root secret file is missing from `worktree.copy`.
- Scripts that need values source the copied file internally (or inherit env from the server command). The follow-on slice is OpenAPI contract-diff.

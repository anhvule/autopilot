# 17: API live upstream-probe

**What to build:** `harness api probe <T> <target>` implements deep-dive §8.4 live calls against the run's localhost server (or an explicit `http://127.0.0.1…` / `https://…` URL). A path target expands to `http://127.0.0.1:{port}<path>`. Bearer comes from `--bearer-var` (or the first set `[api] redact_env` value) via script-side headers — never on argv. Saves the response JSON under `task/<T>/verify/calls/` (`--save A1` → `A1.json`), appends a redacted summary to `task/<T>/verify/calls.md` (request line, status, at most 40 body lines). Secret-bearing probes refuse any host that is not localhost or https; probes never follow redirects. Auth is redacted on every printed and durable line. Not wip→specs promotion, not response-schema validation of the saved body, not auto-running negative auth/validation calls from the diff.

**Blocked by:** 04 (Localhost prove/checks with redacted auth), 16 (API clear `.harness-dev.log` on stop).

**Status:** done

- [x] `harness api probe <T> <target>` hits localhost/`{port}` (or explicit allowed URL)
- [x] Bearer injected script-side from `--bearer-var` / `[api] redact_env` (never argv)
- [x] Saves `task/<T>/verify/calls/<save>.json` and appends redacted `calls.md`
- [x] Secret-bearing probes refuse non-localhost / non-https hosts
- [x] Auth redacted in stdout and durable call artifacts
- [x] Selftests cover happy path, redaction, and host refusal with fakes
- [x] `python3 selftest.py` passes

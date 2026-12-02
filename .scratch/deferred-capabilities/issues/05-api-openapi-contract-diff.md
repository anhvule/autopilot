# 05: OpenAPI contract-diff

**What to build:** On an API-configured run, `harness api contract-diff` fetches the run's OpenAPI document from the localhost server and diffs it against a base spec (explicit URL/path, or the OpenAPI file at the base git ref with `--generated`). It writes `base.json`, `head.json`, `breaking.txt`, and `changelog.txt` under the run's verify artifacts. An undeclared breaking change exits non-zero. Not a full port of staged `contract-diff.sh` (no prod-vs-main attribution loop).

**Blocked by:** 04 (Localhost prove/checks with redacted auth).

**Status:** done

- [x] `harness api contract-diff <T>` fetches head OpenAPI from the run's localhost server
- [x] Base spec comes from `--base` / `[api] contract_base` (URL or file) or `--generated` from the base git ref
- [x] Writes `base.json`, `head.json`, `breaking.txt`, `changelog.txt` under `task/<T>/verify/contract/`
- [x] Breaking change exits non-zero; compatible change exits 0
- [x] Selftests use a fake server and fixture specs
- [x] `python3 selftest.py` passes

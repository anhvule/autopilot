# 06: OpenAPI contract-diff prod-vs-main attribution

**What to build:** When `harness api contract-diff` compares the run's OpenAPI against a prod/explicit `--base` and finds breaks or changes, optionally re-diff against `--generated` from the base git ref and count only findings present in **both**. Prod-only (main-vs-prod) drift goes to Notes; exit non-zero only for attributed breaks. Not a throwaway worktree that boots the base branch to dump OpenAPI live.

**Blocked by:** 05 (OpenAPI contract-diff).

**Status:** done

- [x] `--attribute` with `--base` / `[api] contract_base` also loads the generated base from `--base-ref` (default `origin/<repo.base>`)
- [x] Breaking/changelog lines that appear only in the prod-vs-head diff land in `notes.txt` (main-vs-prod drift)
- [x] Lines present in both diffs stay in `breaking.txt` / `changelog.txt`; exit `1` only when attributed breaking is non-empty
- [x] Without `--attribute`, existing `--base` / `--generated` behavior is unchanged
- [x] Selftests cover real branch break vs prod-only drift with fixture specs
- [x] `python3 selftest.py` passes

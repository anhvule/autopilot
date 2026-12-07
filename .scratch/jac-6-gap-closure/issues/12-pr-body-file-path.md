# 12: `harness pr` resolves `--body-file`

**What to build:** Gap T16. `harness pr` reads `--body-file` relative to the caller's directory (`harness.py:1608`), then runs `gh pr edit --body-file` with `cwd=r.root` (`:1618`, `:1624`), where the relative path doesn't exist. The push has already happened, so the branch updates while the PR body doesn't. Resolve `--body-file` to an absolute path before anything runs, and fail before pushing if the file is missing.

**Blocked by:** None.

**Status:** done

`harness pr` resolves `--body-file` to an absolute path before anything runs, and exits 2 naming the file when it is missing, before the push. `gh pr create` and `gh pr edit` get the absolute path. The version is `0.7.11`.

- [x] With a fake `gh`, a relative `--body-file` reaches `gh pr create` and `gh pr edit` as an absolute path
- [x] A missing body file exits non-zero before any push
- [x] `python3 selftest.py` passes

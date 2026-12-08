# 01: Pull out a "run in a throwaway worktree at a ref" helper

**What to build:** The known-red baseline already makes a throwaway worktree at the run's base sha, prepares it, runs commands there and removes it. Pull that into one helper that takes any ref, so the Reproduction proof (04) and the Forward-port (07) can reuse it. Nothing the owner sees changes.

**Blocked by:** None (can start immediately)

**Status:** done

`worktree_at(run, ref, label)` in `harness.py` makes `.worktrees/_<label>-<key>`, prepares it, and removes it however the block ends. `checks --baseline` and the base test count both use it. Setup stays best effort: a failed setup only shows in `logs/setup-<label>.log`, so 04 must check it before counting a failure on the deployed ref as a reproduction. The version is `0.7.19`.

- [x] `checks --baseline` behaves exactly as before: same known-red result, same base logs, worktree removed afterwards even on failure
- [x] The helper accepts any ref (sha, tag or branch) and always cleans up its worktree
- [x] Existing baseline and known-red selftests pass unchanged; `python3 selftest.py` is green — macOS Python 3.12: 718 passed, 2 failed. Both fail the same way on `main` (`test_ios.OtpTyping` killed-status, `test_plugin_freshness` main-worktree path).

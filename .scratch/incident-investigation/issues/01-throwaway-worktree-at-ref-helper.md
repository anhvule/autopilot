# 01: Pull out a "run in a throwaway worktree at a ref" helper

**What to build:** The known-red baseline already makes a throwaway worktree at the run's base sha, prepares it, runs commands there and removes it. Pull that into one helper that takes any ref, so the Reproduction proof (04) and the Forward-port (07) can reuse it. Nothing the owner sees changes.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] `checks --baseline` behaves exactly as before: same known-red result, same base logs, worktree removed afterwards even on failure
- [ ] The helper accepts any ref (sha, tag or branch) and always cleans up its worktree
- [ ] Existing baseline and known-red selftests pass unchanged; `python3 selftest.py` is green

# 02: Stale plugin warning, install path, version bump

**What to build:** Run gap G1 (plan Q6). JAC-6 ran the plugin from a feature checkout 119 commits behind `origin/main`, and nothing said so. `plugin.json` said `0.7.0` on both.

1. `doctor` prints a WARN (never a FAIL) when the plugin root is a git checkout that is not on `main`, or is behind its upstream. The warning includes the commit count and the one command to fix it. It does not fetch from the network; it compares with the last-fetched remote ref and says how old that is.
2. The guard prints the same warning once per session (state kept per session id), and never blocks.
3. The README documents the install path: load the plugin from a dedicated `main` worktree or an install directory, never the dev checkout.
4. A selftest fails when `skills/`, `hooks/` or `agents/` differ from `origin/main` but `plugin.json`'s version does not. If there is no `origin/main` ref, the test is skipped with a message.

**Blocked by:** None.

**Status:** done

`doctor` and the guard share `skills/build/scripts/plugin_freshness.py`. A git checkout that is not on `main`, or is behind the last-fetched `origin/main`, prints `WARN plugin` with the branch, the commit count, how old that fetch is, and one fix command (`git pull` on `main`, `checkout main && pull` otherwise, or `claude --plugin-dir` when `main` is already checked out in another worktree). Nothing is fetched, and the warning is never a FAIL. A directory that is not itself the git toplevel is quiet. The guard says it once per session id and still exits 0: the line is JSON on stdout (`systemMessage` and `additionalContext`), because Claude Code hides stderr when the hook exits 0. A blocked call keeps the line on stderr instead. `check-version` fails when `skills/`, `hooks/` or `agents/` differ from `origin/main` or from the merge-base but the version did not move with that change, and skips when `origin/main` is absent. The version is now `0.7.1`.

- [x] With a fake plugin root on a feature branch, `doctor` prints WARN with the branch name and how far behind it is, and still exits 0 if nothing else fails
- [x] On `main`, up to date, no warning
- [x] The guard warns once per session, not once per call
- [x] README has the install-path section
- [x] The version-bump selftest fails on a fixture where `skills/` changed and the version did not
- [x] `python3 selftest.py` passes — Linux Python 3.12: 550 passed, 11 failed. The 11 are `test_entry_launcher`, which stop in setUp because this machine has no Python older than 3.11 (ticket 01). `tests/test_plugin_freshness.py`: 21 passed.

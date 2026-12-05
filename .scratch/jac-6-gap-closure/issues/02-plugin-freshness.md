# 02: Stale plugin warning, install path, version bump

**What to build:** Run gap G1 (plan Q6). JAC-6 ran the plugin from a feature checkout 119 commits behind `origin/main`, and nothing said so. `plugin.json` said `0.7.0` on both.

1. `doctor` prints a WARN (never a FAIL) when the plugin root is a git checkout that is not on `main`, or is behind its upstream. The warning includes the commit count and the one command to fix it. It does not fetch from the network; it compares with the last-fetched remote ref and says how old that is.
2. The guard prints the same warning once per session (state kept per session id), and never blocks.
3. The README documents the install path: load the plugin from a dedicated `main` worktree or an install directory, never the dev checkout.
4. A selftest fails when `skills/`, `hooks/` or `agents/` differ from `origin/main` but `plugin.json`'s version does not. If there is no `origin/main` ref, the test is skipped with a message.

**Blocked by:** None.

**Status:** ready-for-agent

- [ ] With a fake plugin root on a feature branch, `doctor` prints WARN with the branch name and how far behind it is, and still exits 0 if nothing else fails
- [ ] On `main`, up to date, no warning
- [ ] The guard warns once per session, not once per call
- [ ] README has the install-path section
- [ ] The version-bump selftest fails on a fixture where `skills/` changed and the version did not
- [ ] `python3 selftest.py` passes

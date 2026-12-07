# 19: Docs: reviewers without the plugin; early simulator notice

**What to build:** Gaps G16 and G7. Doc-only, plus one printed line (plan Q8).

1. G16: outside a plugin session, the named agents `harness:plan-reviewer`, `harness:code-reviewer` and `harness:fresh-eyes-reviewer` don't exist. The build skill says how to run each one without the plugin (the agent file as the prompt, with its model and a cold start). The review-head check is already on main (`harness.py:1454`).
2. G7: doctor already prints the `claude mcp add` command for the UI driver. Add that `harness init` on an iOS repo with no UI driver prints one line saying simulator proof will stop at launch-level evidence unless an XCUITest companion is used (ticket 06).

**Blocked by:** None.

**Status:** done

The build skill has a "Running reviewers without the plugin" section: the agent file as the prompt, its `model` and `effort`, and a cold start. `harness init` on a new iOS run prints one `NOTICE` line when doctor's UI-driver check does not pass, including when the `claude` CLI is missing or times out. A resume prints nothing. The version is `0.7.18`.

- [x] The build skill has the "running reviewers without the plugin" section
- [x] `harness init` on an iOS fixture with no UI driver prints the notice; with one, it doesn't
- [x] `python3 selftest.py` passes — macOS Python 3.12: 715 run, 2 failed (`test_ios.OtpTyping` killed-status, `test_plugin_freshness` main-worktree path), both recorded on `main` by ticket 18.

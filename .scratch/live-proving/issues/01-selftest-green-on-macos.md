# 01: The selftest is green on macOS

**What to build:** CI runs the suite on Ubuntu only, so nothing says it passes on the machine the Live trials use. Run `python3 selftest.py --jobs 4` from an up-to-date `main` on the owner's Mac (Xcode 27.3, Python 3.15). Every failure is fixed here or, when it is not small, becomes its own ticket in this folder.

One failure is already known. `adapters/ios.py` reports a killed `otp_cmd` with `shown = status if 0 < status <= 255 else 1`. A shell that execs the command, as on macOS, reports a kill as minus the signal, so the exit shown is wrong. An uncommitted fix sits in the `fix/selftest-macos-failures` worktree (`shown = 128 - status if status < 0 else status`, with test edits). Take it from there, and check it on Linux too.

CI stays on Ubuntu (plan Q11). No macOS job is added.

**Blocked by:** None.

**Status:** done

**Result, 2026-12-29,** on macOS 26.7.1 (25G241), Xcode 27.3 (27C47), Python 3.15.3, with `python3 selftest.py --jobs 4`:

| Commit | Files | Tests | Failed | Time |
|---|---|---|---|---|
| `81a0cd7`, `main` @ `3e9e217` plus this plan's documents, before any change here | 55 | 1636 | 0 | 1705 s |
| `aecd6ab`, this ticket's branch | 55 | 1639 | 0 | 1489 s |

**What was found:**

- The known failure was fixed on `main` already. #78 brought all three parts of the uncommitted fix: the exit (now in `_fetch_otp`), the comment and `root.resolve()`. Nothing was taken from the `fix-selftest-macos` worktree.
- What was missing is a test for each shape. The one test there saw only the shape the system's own shell gives.
- The overseer's run in the dev checkout failed `test_this_checkout_bumps_the_version_when_plugin_trees_differ`: an untracked `skills/.DS_Store` from Finder counted as a plugin change. A clean worktree does not show this.

**What was done:**

- Two tests. `exec <command>` makes any shell report -9, `<command>; exit $?` makes it report 137. Each checks first that its command has that shape, then that `type --otp` exits 137. With the mapping taken out, the first one fails.
- `.DS_Store` is in `.gitignore`. The version check lists untracked files by git's ignore rules, so the check itself is unchanged. A test with this repo's own rules shows that the Finder files do not count and that a new source file beside them does. It fails without the rule.
- `skills/`, `hooks/` and `agents/` did not change, so the plugin version did not either.

**Known limits:**

- Nothing was run on Linux while this was built; [CI run 52480858258](https://github.com/anhvule/autopilot/actions/runs/52480858258) on the PR did that later. Both shapes were tried under `/bin/dash`, bash and zsh on this Mac, with the same statuses.
- Other files an OS or editor makes (`Thumbs.db`, `*.swp`) still count as a plugin change.
- The hook's fast path had a median of 41.0 ms in the first run and 36.7 ms in the second, with a target under 40 ms. It is printed, not checked.

- [x] The full suite passes on macOS from `main`, and the count is recorded here
- [x] The `otp_cmd` exit is right for a killed command on macOS and on Linux, with a selftest for each shape (Linux: [CI run 52480858258](https://github.com/anhvule/autopilot/actions/runs/52480858258))
- [x] Any failure not fixed here has a ticket in this folder (there is none)
- [x] `python3 selftest.py` passes in CI ([CI run 52480858258](https://github.com/anhvule/autopilot/actions/runs/52480858258)); plugin version bumped when `skills/`, `hooks/` or `agents/` change (none did)

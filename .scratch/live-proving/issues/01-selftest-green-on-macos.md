# 01: The selftest is green on macOS

**What to build:** CI runs the suite on Ubuntu only, so nothing says it passes on the machine the Live trials use. Run `python3 selftest.py --jobs 4` from an up-to-date `main` on the owner's Mac (Xcode 27.3, Python 3.15). Every failure is fixed here or, when it is not small, becomes its own ticket in this folder.

One failure is already known. `adapters/ios.py` reports a killed `otp_cmd` with `shown = status if 0 < status <= 255 else 1`. A shell that execs the command, as on macOS, reports a kill as minus the signal, so the exit shown is wrong. An uncommitted fix sits in the `fix/selftest-macos-failures` worktree (`shown = 128 - status if status < 0 else status`, with test edits). Take it from there, and check it on Linux too.

CI stays on Ubuntu (plan Q11). No macOS job is added.

**Blocked by:** None.

**Status:** ready-for-agent

- [ ] The full suite passes on macOS from `main`, and the count is recorded here
- [ ] The `otp_cmd` exit is right for a killed command on macOS and on Linux, with a selftest for each shape
- [ ] Any failure not fixed here has a ticket in this folder
- [ ] `python3 selftest.py` passes in CI; plugin version bumped when `skills/`, `hooks/` or `agents/` change

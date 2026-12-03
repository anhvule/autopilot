# 07: One-shot tx arming; shell taps refused

**What to build:** The tap guard, tightened (BP §8, iOS §7.6). Arming a tx proof lets **one** value-moving tap through: the guard clears the arming when it allows that tap, and journals both the arming and the tap. The 15-minute limit stays as a ceiling. During an iOS run, the guard refuses shell commands that tap outside the UI driver (`axe`, `idb ui`, `cliclick`, `osascript` clicks), armed or not, and says to use the UI driver. The same commands outside an iOS run are untouched.

**Blocked by:** 02 (Hooks find Python 3.11+ and fail closed). Both change the guard.

**Status:** ready-for-agent

- [ ] Arm, tap a value-moving control → allowed; a second tap → refused
- [ ] Arm, wait past 15 minutes, tap → refused
- [ ] Each shell tap tool is refused during an iOS run, armed or not
- [ ] The same commands outside an iOS run are allowed
- [ ] Each arming and each consumed tap is a journal line
- [ ] Tested through the hook command as Claude Code runs it (test point A)
- [ ] `python3 selftest.py` passes

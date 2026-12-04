# 11: Seeds typed by script

**What to build:** Gap analysis S3, first part (plan Q21). `harness ios type --text-env VAR --env-file F`:

- reads the variable from the env file itself;
- checks through the UI driver's accessibility dump that the focused field reads as masked, and refuses otherwise;
- types the value through the driver;
- prints, logs and journals only the character count.

The guard and the generated `Bash` deny rules let exactly this command through during an iOS run, although it names a secret file. Every other shell use of the driver stays refused. `doctor` checks the driver is installed.

First step: choose the UI driver (AXe or idb) and say why in the PR.

**Blocked by:** 09 (both change how the guard treats shell commands during an iOS run).

**Status:** ready-for-agent

- [ ] With a fake driver showing a masked field, the value is typed and only its length is printed
- [ ] With an unmasked field, typing is refused and nothing is typed
- [ ] The value appears in no run file, log or journal (searched in the test)
- [ ] The guard allows `harness ios type …` naming the env file and refuses `cat` of the same file
- [ ] A direct shell call to the driver is still refused
- [ ] `doctor` fails when the driver is missing
- [ ] Tested through the hook command (A) and the harness CLI with a fake driver (B)
- [ ] `python3 selftest.py` passes

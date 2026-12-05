# 11: Seeds typed by script

**What to build:** Gap analysis S3, first part (plan Q21). `harness ios type --text-env VAR --env-file F`:

- reads the variable from the env file itself;
- checks through the UI driver's accessibility dump that the focused field reads as masked, and refuses otherwise;
- types the value through the driver;
- prints, logs and journals only the character count.

The guard and the generated `Bash` deny rules let exactly this command through during an iOS run, although it names a secret file. Every other shell use of the driver stays refused. `doctor` checks the driver is installed.

First step: choose the UI driver (AXe or idb) and say why in the PR.

**Blocked by:** 09 (both change how the guard treats shell commands during an iOS run).

**Status:** done

The typing driver is AXe. `axe type --stdin` keeps the seed off the command line; `idb ui text` would put it there. `axe describe-ui` is the accessibility dump. It has no focus bit, and requesting traits returns an empty tree on Xcode 27, so a dump with no focus flag is typed only when the screen has exactly one text field and that field is `SecureTextField` (or its role says secure as its own word; `insecure` does not count) and the dump does not show the value. A text view counts as a text field. A `focused` flag, when present, is where the keystrokes land, and that element must be the masked field even when it is not a text field. The command is `harness ios type <T> --text-env VAR --env-file F`, the same shape as the other `harness ios` commands. During an iOS run the guard allows that command to name the env file when it is the whole command and the path is literal. A substitution, a second command, `env -S`, or an assignment to `HARNESS_AXE` is refused. `env -S 'cat -- .env'` is refused on its own too. A missing file is reported without its path. The generated Bash deny rules name read verbs, so they do not match this command, and `cat` of the same file still matches.

- [x] With a fake driver showing a masked field, the value is typed and only its length is printed
- [x] With an unmasked field, typing is refused and nothing is typed
- [x] The value appears in no run file, log or journal (searched in the test)
- [x] The guard allows `harness ios type …` naming the env file and refuses `cat` of the same file
- [x] A direct shell call to the driver is still refused
- [x] `doctor` fails when the driver is missing
- [x] Tested through the hook command (A) and the harness CLI with a fake driver (B)
- [x] `python3 selftest.py` passes on Linux with Python 3.12: 516 tests, 0 failures

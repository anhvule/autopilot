# 03: Guard closes the remaining secret-read paths

**What to build:** Gap analysis S1, guard side (plan Q13). The guard refuses the secret reads that deny rules cannot express:

- a Grep with a folder path, or none, when that folder holds a secret-named file the Grep tool would search;
- interpreter one-liners (`python -c`, `node -e`, `ruby -e`, `perl -e`) naming a secret file;
- `source` or `.` of a secret file, and `<` redirection from one;
- `git show`, `git diff`, `git log -p` and `git cat-file` on a secret path;
- `printenv`, `env` or `set` in any command that also sources a secret file.

Whatever still gets through is listed under a "stated limits" heading in the build references.

First step: check whether the Grep tool skips git-ignored files. If it does, only secret files git does not ignore count for the folder rule.

**Blocked by:** 02 (One secret list).

**Status:** done

- [x] Each form above is refused with a message naming the file
- [x] The same commands on non-secret files are allowed (one test each)
- [x] Grep over a folder with no searchable secret file is allowed
- [x] The references list the remaining stated limits
- [x] Tested through the hook command (test point A)
- [x] `python3 selftest.py` passes on Linux with Python 3.12: 415 tests, 0 failures

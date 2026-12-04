# 09: Guard refuses `eval` and variable-held commands in iOS runs

**What to build:** Gap analysis S4, first part (plan Q20). During an iOS run the guard refuses any Bash command that uses `eval`, whose command word is a variable expansion (`$X`, `${X}`, `"$X"`), or that runs `bash -c` or `sh -c`. This fails closed instead of trying to parse what the indirection would run. Outside iOS runs nothing changes. The `eval` limitation is removed from the iOS reference.

**Blocked by:** 03 (same guard code).

**Status:** done

- [x] Each form above is refused during an iOS run with a message
- [x] The same commands outside an iOS run are allowed. Plain `bash -c` and `sh -c` stay refused by the existing stall rule; `eval`, a variable command word, and the spellings that rule misses (`/bin/bash -c`, `bash -lc`) are allowed
- [x] Ordinary commands that use variables as arguments (not as the command word) are allowed
- [x] The reference no longer lists `eval` as a stated limit
- [x] Tested through the hook command (test point A)
- [x] `python3 selftest.py` passes on Linux with Python 3.12: 489 tests, 0 failures

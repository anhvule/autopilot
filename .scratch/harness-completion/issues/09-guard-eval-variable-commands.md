# 09: Guard refuses `eval` and variable-held commands in iOS runs

**What to build:** Gap analysis S4, first part (plan Q20). During an iOS run the guard refuses any Bash command that uses `eval`, whose command word is a variable expansion (`$X`, `${X}`, `"$X"`), or that runs `bash -c` or `sh -c`. This fails closed instead of trying to parse what the indirection would run. Outside iOS runs nothing changes. The `eval` limitation is removed from the iOS reference.

**Blocked by:** 03 (same guard code).

**Status:** ready-for-agent

- [ ] Each form above is refused during an iOS run with a message
- [ ] The same commands outside an iOS run are allowed
- [ ] Ordinary commands that use variables as arguments (not as the command word) are allowed
- [ ] The reference no longer lists `eval` as a stated limit
- [ ] Tested through the hook command (test point A)
- [ ] `python3 selftest.py` passes

# 12: OTP typed by script

**What to build:** Gap analysis S3, second part (plan Q21). `harness ios type --otp` runs the repo's `[ios] otp_cmd`, which fetches a code from a test inbox, types it the same way as ticket 11, and discards the command's output. A failing or empty `otp_cmd` is retried once, then fails with its exit code but never its output. The model never sees the code.

**Blocked by:** 11 (Seeds typed by script).

**Status:** done

`harness ios type <T> --otp` runs `[ios] otp_cmd` in the worktree and types the first line of its stdout through AXe, under the same masked-field rules as seed typing. Surrounding whitespace is not part of the code. The command's other stdout and all of its stderr are discarded. A non-zero exit or a blank code is retried once. The second non-zero exit is the harness exit code, and the message names that status without the output. A blank code is not a success: the harness exits 1 and says `otp_cmd produced no code`. An unmasked field is refused before `otp_cmd` runs. `--otp` does not take `--text-env` or `--env-file`. With no `[ios] otp_cmd`, the command fails and names the setting. During an iOS run the guard allows `harness ios type <T> --otp` only as the whole command. Assigning `HARNESS_AXE` on it is refused, because that program's stdin is the code. Running `otp_cmd` itself from the shell still prints the code; the safe path is this command. A blank first line is not a code, even when a later line has text.

- [x] With a fake `otp_cmd`, the code is typed and only its length is printed
- [x] The code appears in no run file, log or journal
- [x] An `otp_cmd` that fails twice makes `type --otp` fail without printing its output
- [x] With no `otp_cmd` configured, `type --otp` fails with a setup message
- [x] Tested through the harness CLI with a fake driver and fake OTP command (test point B)
- [x] `python3 selftest.py` passes on Linux with Python 3.12: 529 tests, 0 failures

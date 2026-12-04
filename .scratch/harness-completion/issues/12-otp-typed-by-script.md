# 12: OTP typed by script

**What to build:** Gap analysis S3, second part (plan Q21). `harness ios type --otp` runs the repo's `[ios] otp_cmd`, which fetches a code from a test inbox, types it the same way as ticket 11, and discards the command's output. A failing or empty `otp_cmd` is retried once, then fails with its exit code but never its output. The model never sees the code.

**Blocked by:** 11 (Seeds typed by script).

**Status:** ready-for-agent

- [ ] With a fake `otp_cmd`, the code is typed and only its length is printed
- [ ] The code appears in no run file, log or journal
- [ ] An `otp_cmd` that fails twice makes `type --otp` fail without printing its output
- [ ] With no `otp_cmd` configured, `type --otp` fails with a setup message
- [ ] Tested through the harness CLI with a fake driver and fake OTP command (test point B)
- [ ] `python3 selftest.py` passes

# 11: Run lock with an owner and `--take-over`

**What to build:** Gap G17 (plan Q17). Two sessions drove JAC-6 at once. The flock is held only while `init` runs, and RESUME returns at once (`harness.py:646-649`), so nothing records who owns the run.

The run's lock file records the holder's pid, start time and a heartbeat. Every harness command on the run refreshes the heartbeat when it is called by the holder. `init` on resume refuses while another holder is live: its pid exists and its heartbeat is under 30 minutes old. The message names the holder and says how to take over. `init --take-over` replaces the holder and journals the handover. A stale holder is replaced automatically, and that is journaled too.

**Blocked by:** None.

**Status:** done

`task/<T>/.lock` records the one-shot shell's pid and start time, the session process and its start time, and a heartbeat. The session is the shell's parent (a direct invoke is its own session); `CLAUDE_PID` is that session when it is set. A session id from `HARNESS_SESSION`, `HARNESS_API_SESSION`, or `CLAUDE_SESSION_ID` is recorded when one is set; none is required. The shell exiting does not release the run while the session process is alive. Every harness command on the run refreshes the heartbeat when its shell or session is that holder, including on a timer while the command is still running, and leaves the file alone otherwise. `init` on resume exits non-zero while another session is that same process and the heartbeat is under 30 minutes old, and the message names the holder and `harness init <T> --take-over`. `--take-over` replaces a live holder and journals the old and new pid. An unattended run cannot pass it. A dead session, a different start time, or a heartbeat older than 30 minutes is replaced and journaled without the flag. The flock still covers only the `init` process, so two inits cannot create the run twice. The version is `0.7.10`.

- [x] A second `init` while a live holder exists exits non-zero and names the holder
- [x] `--take-over` succeeds and journals old and new holder
- [x] A holder with a dead pid, or a heartbeat older than 30 minutes, is replaced automatically, with a journal line
- [x] Holder identity works without any Claude-specific environment variable (pid plus start time); a session id is recorded when one is present
- [x] `python3 selftest.py` passes — Linux Python 3.12: 645 passed, 11 failed. The 11 are `test_entry_launcher`, which stop in setUp because this machine has no Python older than 3.11 (ticket 01). `tests/test_run_lock.py`: 15 passed.

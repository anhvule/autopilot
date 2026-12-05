# 11: Run lock with an owner and `--take-over`

**What to build:** Gap G17 (plan Q17). Two sessions drove JAC-6 at once. The flock is held only while `init` runs, and RESUME returns at once (`harness.py:646-649`), so nothing records who owns the run.

The run's lock file records the holder's pid, start time and a heartbeat. Every harness command on the run refreshes the heartbeat when it is called by the holder. `init` on resume refuses while another holder is live: its pid exists and its heartbeat is under 30 minutes old. The message names the holder and says how to take over. `init --take-over` replaces the holder and journals the handover. A stale holder is replaced automatically, and that is journaled too.

**Blocked by:** None.

**Status:** ready-for-agent

- [ ] A second `init` while a live holder exists exits non-zero and names the holder
- [ ] `--take-over` succeeds and journals old and new holder
- [ ] A holder with a dead pid, or a heartbeat older than 30 minutes, is replaced automatically, with a journal line
- [ ] Holder identity works without any Claude-specific environment variable (pid plus start time); a session id is recorded when one is present
- [ ] `python3 selftest.py` passes

# 01: Green suite on macOS: dead-group kill, free test port

**What to build:** `python3 selftest.py` passes with no failures on macOS (gap analysis D3, D4). When the API adapter stops a run's server and the process already exited without being reaped, macOS answers the process-group signal with a permission error. That counts as "already stopped", the same as "no such process". The port-ledger test that hardcodes 8800 uses a port it finds free, so another local app cannot fail it. Every later ticket's done bar depends on this one.

**Blocked by:** None (can start immediately).

**Status:** ready-for-review

- [x] The "already running, unhealthy, restarts" API test passes on macOS ten runs in a row
- [x] A test makes the process-group signal raise a permission error and the server counts as stopped (the one lower-level test in the spec)
- [x] No test depends on 8800 or 9300 being free
- [ ] `python3 selftest.py` passes on macOS with Python 3.12: 0 failures

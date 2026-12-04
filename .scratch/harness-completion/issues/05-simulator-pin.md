# 05: Per-machine simulator pin

**What to build:** Gap analysis I1 (plan Q15). iOS runs pick their simulator from a **simulator pin**: a git-ignored, per-machine JSON file in the repo's harness folder holding a device type id and a runtime id. Two environment variables override it. The harness never picks a runtime by version. With no pin, `harness ios sim` and `doctor` fail and print the newest installed runtime and a matching device as a suggested pin. Bootstrap makes sure the file is ignored in solo and team repos. The iOS fingerprint hook adds the runtime, so a proof on one runtime is stale on another. `references/ios.md` drops "newest runtime". The hub's refusal of device pins in contracts is unchanged.

**Blocked by:** 01 (Green suite).

**Status:** done

- [x] With a pin naming the older of two fake runtimes, the sim claim uses that runtime
- [x] The environment overrides beat the file
- [x] With no pin, the sim claim and `doctor` exit non-zero and print a suggested pin
- [x] A pin naming a runtime that is not installed fails with a clear message
- [x] Changing the pinned runtime makes existing proofs stale at `done`
- [x] The pin file is ignored after bootstrap on a solo repo
- [x] Tested through the harness CLI with `fake_simctl` (test point B)
- [x] `python3 selftest.py` passes on Linux with Python 3.12: 440 tests, 0 failures

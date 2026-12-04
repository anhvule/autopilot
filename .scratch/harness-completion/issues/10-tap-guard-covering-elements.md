# 10: Tap guard hit-tests covering elements

**What to build:** Gap analysis S4, second part (plan Q20).

- The guard's post-tool step caches each UI snapshot's elements with frames, draw order and a timestamp.
- A tap's point (the centre of its element) is hit-tested against elements drawn later. Landing on a value control is refused.
- Labels "Confirm" and "Approve" (plus `[ios] approve_words`) are refused unless the run is armed; an allowed tap still consumes the one-shot arming.
- A tap is refused when the latest snapshot is older than 60 seconds or has no frames.

First step: check whether the simulator MCP's snapshot reports element frames. If it does not, build the fallback instead: refuse any tap on a screen where a value control is visible. Record which one you built in the PR.

**Blocked by:** 09 (same guard code).

**Status:** ready-for-agent

- [ ] A tap on an innocent control whose centre is covered by a later "Send" button is refused
- [ ] The same tap with nothing covering it is allowed
- [ ] A "Confirm" tap is refused unarmed, allowed once armed, and the arming is consumed
- [ ] A snapshot older than 60 seconds, or one without frames, refuses the tap
- [ ] Tested through the hook command with snapshot fixtures (test point A)
- [ ] `python3 selftest.py` passes

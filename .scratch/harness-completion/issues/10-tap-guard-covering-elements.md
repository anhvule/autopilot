# 10: Tap guard hit-tests covering elements

**What to build:** Gap analysis S4, second part (plan Q20).

- The guard's post-tool step caches each UI snapshot's elements with frames, draw order and a timestamp.
- A tap's point (the centre of its element) is hit-tested against elements drawn later. Landing on a value control is refused.
- Labels "Confirm" and "Approve" (plus `[ios] approve_words`) are refused unless the run is armed; an allowed tap still consumes the one-shot arming.
- A tap is refused when the latest snapshot is older than 60 seconds or has no frames.

First step: check whether the simulator MCP's snapshot reports element frames. If it does not, build the fallback instead: refuse any tap on a screen where a value control is visible. Record which one you built in the PR.

**Blocked by:** 09 (same guard code).

**Status:** done

Built the hit-test. mobilebuildmcp 2.7.1 reports element frames on the structured capture (`frame.x`, `frame.y`, `frame.width`, `frame.height`); the compact text does not. The guard uses those frames. A snapshot that arrives without them refuses the tap. The fallback (refuse every tap while a value control is visible) was not needed.

- [x] A tap on an innocent control whose centre is covered by a later "Send" button is refused
- [x] The same tap with nothing covering it is allowed
- [x] A "Confirm" tap is refused unarmed, allowed once armed, and the arming is consumed
- [x] A snapshot older than 60 seconds, or one without frames, refuses the tap
- [x] Tested through the hook command with snapshot fixtures (test point A)
- [x] `python3 selftest.py` passes on Linux with Python 3.12: 495 tests, 0 failures

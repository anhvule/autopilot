# 10: Tap guard hit-tests covering elements

**What to build:** Gap analysis S4, second part (plan Q20).

- The guard's post-tool step caches each UI snapshot's elements with frames, draw order and a timestamp.
- A tap's point (the centre of its element) is hit-tested against elements drawn later. Landing on a value control is refused.
- Labels "Confirm" and "Approve" (plus `[ios] approve_words`) are refused unless the run is armed; an allowed tap still consumes the one-shot arming.
- A tap is refused when the latest snapshot is older than 60 seconds or has no frames.

First step: check whether the simulator MCP's snapshot reports element frames. If it does not, build the fallback instead: refuse any tap on a screen where a value control is visible. Record which one you built in the PR.

**Blocked by:** 09 (same guard code).

**Status:** done

mobilebuildmcp 2.7.1's MCP capture is compact (`targets` / `scroll` / `text` rows, plus `count`) and has no frames. That path is the fallback: a listed value-moving control refuses every tap, and a screen that lists none is allowed. A `count` higher than the listed rows refuses the tap, because a value control may have been left out. An `elements` array that does carry a frame for every element is hit-tested: the centre of the named element is tested against later elements, and landing on a value-moving control is refused.

- [x] A tap on an innocent control whose centre is covered by a later "Send" button is refused
- [x] The same tap with nothing covering it is allowed
- [x] A "Confirm" tap is refused unarmed, allowed once armed, and the arming is consumed
- [x] A snapshot older than 60 seconds refuses the tap. A compact snapshot with no frames refuses every tap while a value control is listed, and allows a tap when none is
- [x] Tested through the hook command with snapshot fixtures (test point A)
- [x] `python3 selftest.py` passes on Linux with Python 3.12: 501 tests, 0 failures

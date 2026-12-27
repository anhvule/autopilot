# 17: Guard fast path

**What to build:** The guard is cheap where it has nothing to do. A call outside a harness repo that names no secret-shaped path is answered without loading the harness, and the interpreter lookup is cached. Stories 48–50.

**Blocked by:** 01

**Status:** done

**Decided by the owner, 2026-12-27:**

- CI fails when the fast path loads the harness, an adapter or a network module, or starts a program. The median time is printed beside the 40 ms target and fails nothing.
- The cache is in `~/.harness`. An entry counts only while PATH still gives that file and the file is unchanged. A Python only uv knows is not cached.
- A `python3` that is 3.11+ runs the hook itself, and comes before `python3.13` (ADR 0004).
- The stale-plugin check runs once per session in every repo, on the first call, whether or not it finds something.

- [x] The launcher caches the resolved interpreter by path and modification time and starts no version probe on a cache hit
- [x] On the fast path the guard imports neither the harness, an adapter, nor a network module, asserted by a selftest that lists loaded modules
- [x] Secret rules still run everywhere
- [x] A stale or unreadable cache falls back to the full lookup and still fails closed
- [x] Median hook time on the fast path is under 40 ms on the CI runner, printed by the selftest
- [x] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

# 17: Guard fast path

**What to build:** The guard is cheap where it has nothing to do. A call outside a harness repo that names no secret-shaped path is answered without loading the harness, and the interpreter lookup is cached. Stories 48–50.

**Blocked by:** 01

**Status:** ready-for-agent

- [ ] The launcher caches the resolved interpreter by path and modification time and starts no version probe on a cache hit
- [ ] On the fast path the guard imports neither the harness, an adapter, nor a network module, asserted by a selftest that lists loaded modules
- [ ] Secret rules still run everywhere
- [ ] A stale or unreadable cache falls back to the full lookup and still fails closed
- [ ] Median hook time on the fast path is under 40 ms on the CI runner, printed by the selftest
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

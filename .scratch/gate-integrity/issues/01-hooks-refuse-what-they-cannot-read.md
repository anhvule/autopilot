# 01: Hooks refuse what they cannot read

**What to build:** A hook that cannot understand its input, or cannot load, refuses. The guard exits 2 on an event it cannot parse. The session-end hook never exits 1. An adapter name the harness does not know fails the command instead of falling back to the Generic adapter. Stories 1–3.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] The guard exits 2 with one line when stdin is not a valid event
- [ ] The session-end hook exits 0 or 2 on an import failure, never 1, and ADR 0004 records why a session-end hook may exit 0 with no interpreter
- [ ] An unknown `[adapter] name` exits 2 from every harness command and from the guard; a known adapter whose import fails also exits 2
- [ ] `doctor` reports an unknown adapter name
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

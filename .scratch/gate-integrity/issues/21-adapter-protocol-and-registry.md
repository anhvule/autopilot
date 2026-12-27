# 21: Adapter protocol and registry

**What to build:** ADR 0001 holds again. One typed adapter protocol names every hook, a registry maps names to adapters, and the guard, session-end hook, Bootstrap, probes and CLI registration go through it. A third adapter needs no core edit. Stories 53–54, 56.

**Blocked by:** 20

**Status:** ready-for-agent (the first of two PRs is done)

**Decided by the owner, 2026-12-27:**

- Two PRs. First the protocol, the registry and everything outside the guard's rules. Then the guard: a plain module, with its iOS and API rules in their adapters, compared with the old guard on the same calls.
- A third adapter is added with a line in the plugin's registry. A repo's config can only pick a registered name.
- The guard loads every adapter, and `api.py` loads the network library only when it is used. A broken adapter still refuses every call, in a repo of any stack. Session end loads them all too (ADR 0004).
- An adapter does not name its own gate files here: that would make the guard stricter. It is ticket 25.

- [x] Every optional hook is declared once on the protocol; no hand-rolled attribute lookups remain
- [ ] The core, the guard, Bootstrap and probes import no adapter by name
- [ ] Tap guard, shell-tap and type-command rules are supplied by the iOS adapter; port and session-end rules by the API adapter
- [x] Placeholder expansion and excluded paths come from the adapter
- [ ] The guard is a plain importable module with only its imports guarded for ADR 0004
- [x] A selftest registers a throwaway third adapter without touching core files
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

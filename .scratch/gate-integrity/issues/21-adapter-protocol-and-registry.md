# 21: Adapter protocol and registry

**What to build:** ADR 0001 holds again. One typed adapter protocol names every hook, a registry maps names to adapters, and the guard, session-end hook, Bootstrap, probes and CLI registration go through it. A third adapter needs no core edit. Stories 53–54, 56.

**Blocked by:** 20

**Status:** ready-for-agent

- [ ] Every optional hook is declared once on the protocol; no hand-rolled attribute lookups remain
- [ ] The core, the guard, Bootstrap and probes import no adapter by name
- [ ] Tap guard, shell-tap and type-command rules are supplied by the iOS adapter; port and session-end rules by the API adapter
- [ ] Placeholder expansion and excluded paths come from the adapter
- [ ] The guard is a plain importable module with only its imports guarded for ADR 0004
- [ ] A selftest registers a throwaway third adapter without touching core files
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

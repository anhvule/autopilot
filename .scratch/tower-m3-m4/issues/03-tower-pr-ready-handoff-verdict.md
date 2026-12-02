# 03: Tower PR-ready notice carries handoff verdict

**What to build:** When the Ledger hits delivered, the PR-ready phone message includes title, handoff verdict, and link — not bare status text.

**Blocked by:** None (can start immediately).

**Status:** resolved

- [x] A delivered Ledger ticket produces a PR-ready notice with title, handoff verdict, and link
- [x] Missing handoff fields degrade gracefully without inventing a verdict
- [x] Selftest covers the enriched message shape on fakes
- [x] `python3 selftest.py` passes

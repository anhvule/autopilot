# 04: Localhost prove/checks with redacted auth

**What to build:** On an API-configured run, `prove` / `checks` can hit the run’s localhost server so live acceptance items verify against the worktree under test. Auth material (bearer tokens, secrets) is redacted in logs and evidence so it never lands in verify artifacts or transcripts.

**Blocked by:** 02 (API adapter opt-in with per-run port-ledgered server).

**Status:** done

- [x] `prove` / `checks` target the run’s localhost server
- [x] Auth material is redacted in logs and evidence
- [x] Selftests use a fake server and assert redaction in durable artifacts
- [x] `python3 selftest.py` passes

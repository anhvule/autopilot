# 03: Contract diff sees fields, types and enums

**What to build:** Gap analysis D2, first half. `harness api contract-diff` compares schemas, not only paths, methods and status codes. Breaking: a removed response field; a changed type (request or response); a request field or parameter that becomes required, or a new required one; a removed enum value. Compatible, changelog only: added optional fields, added enum values, added endpoints. `$ref` is followed within the same document only; a `$ref` to another file is reported as "not compared". Each breaking entry is one stable line (method, path, location, field, kind) that a ticket contract can quote exactly.

**Blocked by:** 01 (Green suite on macOS).

**Status:** ready-for-agent

- [ ] The gap analysis repro (remove a response field; change another from string to integer) gives two breaking entries
- [ ] Each breaking kind has a test; each compatible kind lands in the changelog only
- [ ] A cross-file `$ref` is reported as not compared, never silently passed
- [ ] JSON only; no `oasdiff`, no YAML, no booting the base branch
- [ ] Tested through `harness api contract-diff` against the fake API server (test point B)
- [ ] `python3 selftest.py` passes

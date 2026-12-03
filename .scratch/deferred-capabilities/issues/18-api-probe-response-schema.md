# 18: API probe response-schema validation

**What to build:** `harness api probe` gains `--schema <json-schema-file>`. After saving the call under `task/<T>/verify/calls/`, parse the response body as JSON and validate it against that schema (deep-dive §8.4 shape items). Stdlib-only subset: `type`, `required`, `properties`, `items`, `enum`, `additionalProperties` (bool), and same-document `$ref` to `#/definitions/…` or `#/components/schemas/…`. A mismatch exits non-zero and writes redacted errors to `verify/calls/<save>.schema.txt` (also noted in `calls.md`); a match prints `SCHEMA ok`. Missing `--schema` leaves existing probe behavior unchanged. Schema path is absolute or relative to the worktree root. Not OpenAPI auto-lookup by path/method, not full Draft 2020-12 / format validators, not auto negative auth/validation calls from the diff, not wip→specs promotion.

**Blocked by:** 17 (API live upstream-probe).

**Status:** done

- [x] `--schema <file>` validates the saved probe body as JSON against that schema
- [x] Validation failure exits non-zero and writes `verify/calls/<save>.schema.txt` (auth redacted)
- [x] Validation success prints `SCHEMA ok`; call artifacts still written
- [x] Missing `--schema` is unchanged probe behavior
- [x] Stdlib-only schema subset (no jsonschema dependency)
- [x] Selftests cover match, mismatch, invalid JSON body, and no-schema path
- [x] `python3 selftest.py` passes

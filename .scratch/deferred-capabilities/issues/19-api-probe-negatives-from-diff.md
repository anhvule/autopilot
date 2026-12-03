# 19: API probe negative auth/validation calls from the diff

**What to build:** `harness api probe` gains `--negatives`. After the positive call (and optional `--schema` on that call only), when the worktree diff touches auth or validation paths, also issue companion negative calls against the same target (deep-dive §8.4):
- Auth touch → same method/URL with Authorization omitted; expect HTTP 401 or 403; save `<save>-noauth`
- Validation touch → for POST/PUT/PATCH only, same URL with Bearer kept and body `{"__harness_invalid":true}`; expect HTTP 400 or 422; save `<save>-bad`
Changed paths come from `--changed-since` (default `origin/<repo.base>` when no `--path`) and/or repeated `--path`, same as coverage-map. Without those touches: print `NEGATIVES skipped` and exit 0. `--path` / `--changed-since` without `--negatives` is a usage error. Wrong status exits non-zero; auth still redacted. Not OpenAPI auto-lookup, not full Draft 2020-12 / format validators, not wip→specs promotion.

**Blocked by:** 18 (API probe response-schema validation).

**Status:** done

- [x] `--negatives` runs auth companion (`<save>-noauth`) when the diff touches auth paths
- [x] `--negatives` runs validation companion (`<save>-bad`) when the diff touches validation paths and the method is POST/PUT/PATCH
- [x] Unrelated diff prints `NEGATIVES skipped`; GET+validation-only skips the bad-body call
- [x] Wrong companion status exits non-zero; call artifacts still written
- [x] `--path` / `--changed-since` require `--negatives`; missing flag leaves probe unchanged
- [x] Selftests cover classify, skip, auth/validation companions, failure, and changed-since
- [x] `python3 selftest.py` passes

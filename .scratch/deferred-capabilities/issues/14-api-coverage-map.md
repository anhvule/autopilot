# 14: API e2e coverage-map select + generate unmapped

**What to build:** `harness api coverage-map <T>` loads the worktree coverage map (default `e2e/coverage-map.yaml`, override `[api] coverage_map`), selects e2e tags for changed paths (`--changed-since <ref>`, default `origin/<repo.base>` / base; optional repeated `--path`), always includes `smoke`, lists unmapped `src/` and migration paths, and with `--generate` appends each unmapped path as a match glob onto the nearest area in that worktree map (deep-dive §8.3 verify map-extend; worktree file only — not a separate main-checkout write; creates the map when missing). Upstream-tagged areas still count as mapped; their tags are excluded unless `--include-upstream`. Missing map with no `--generate` (or nothing to generate) is a skip (exit 0). Not a vitest e2e runner, not DB seed, not clearing `.harness-dev.log` on stop.

**Blocked by:** 13 (API e2e DB seed).

**Status:** done

- [x] `harness api coverage-map <T>` loads the map and prints selected tags (`smoke` always)
- [x] Changed paths come from `--changed-since` and/or `--path`
- [x] Unmapped `src/` / migration paths are listed
- [x] `--generate` appends unmapped globs to the nearest area in the worktree map
- [x] Upstream areas still count as mapped; their tags stay out unless `--include-upstream`
- [x] Missing map is a skip (exit 0) without `--generate`; `--generate` creates the map for candidates
- [x] Selftests cover select, unmapped, generate, upstream filter, missing map, generate-creates
- [x] `python3 selftest.py` passes

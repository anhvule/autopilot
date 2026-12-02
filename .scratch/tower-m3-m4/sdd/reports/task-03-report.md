# Task 03 report — PR-ready handoff verdict (gap review)

**Status:** DONE (one review fix)
**Branch:** `integrate/tower-m3-m4` (implementation commit `1adcc21`)
**Commits:** SDD gap-review package + selftest for empty Needs-you section

The research pack describes the tree *before* ticket 03. That work already landed in `1adcc21` and remains intact through later M3/M4 commits on integrate. Review against §03 found behavior correct; code-review asked for an empty-section degrade selftest (seams: missing handoff / missing sections).

## What I found vs research gaps

| Research gap (§03) | Current code |
|---|---|
| Message shape is bare `PR ready · {detail}` | `delivered_text` builds `PR ready · {title} · {verdict} · {link}`, omitting any missing piece. Falls back to `detail` or `tid` only when title, verdict, and link are all empty. |
| Tower does not read Autopilot config for repo paths / handoff.md | `autopilot_repos()` reads `~/.harness/autopilot/config.toml` `[repos.<name>].path`. `ledger_events` passes that map into `delivered_text` → `handoff_verdict(repo_path, tid)`. |
| No defined "verdict" field — map Needs-you without inventing | `handoff_verdict` uses `harness.sections(...).get("needs you")`, joins non-empty lines, returns `""` when the file or section is missing/blank. Does not synthesize "Nothing needs you. Good to ship." |
| Selftest for enriched shape + graceful degrade | `test_delivered_pr_ready_includes_title_handoff_verdict_and_link`, `test_delivered_without_handoff_omits_verdict_without_inventing`, and `test_delivered_with_empty_needs_you_omits_verdict_without_inventing`. Older `test_blocked_and_delivered_are_sent_to_the_owner_chat_only` still covers link-only when title/handoff absent. |

Suggested cases from `tests.md`:

- Delivered message includes title, verdict snippet, link — met.
- Missing handoff omits verdict without fabricating — met (missing file; empty Needs-you and missing repo path also yield omit, verified manually).

Acceptance:

- Delivered Ledger ticket → PR-ready with title, handoff verdict, and link. Met (`delivered_text` + `run_pass` via `ledger_events`).
- Missing handoff fields degrade without inventing a verdict. Met (`handoff_verdict` returns `""`; parts filter drops empties).
- Selftest covers enriched shape on fakes. Met (two dedicated tests + updated owner-chat delivery case).
- `python3.12 selftest.py` passes. Met (below).

Ledger remains read-only (`test_the_ledger_is_never_written`). Autopilot was not changed to embed verdict in `detail`; Tower reads handoff on disk.

## What I fixed

- Added `test_delivered_with_empty_needs_you_omits_verdict_without_inventing` so empty `## Needs you` is covered the same way as a missing handoff file (code already omitted; test was the gap).

## Tests

- `python3.12 tower/selftest.py` on delivered/handoff/ledger-never-written/rules-filter cases → 5 tests, OK
- Manual: empty `## Needs you` and missing Autopilot repo path both produce `PR ready · T · https://x/3` (no invented verdict)
- `python3.12 selftest.py` → Ran 176 tests, OK (50.5s)

## Files changed

- `tower/selftest.py` — empty Needs-you degrade case
- SDD package: brief, review diff, this report, progress ledger

## Self-review

- Checked `autopilot_repos`, `handoff_verdict`, `delivered_text`, and `ledger_events` against the brief, not against a greenfield reading of the old “missing seams” list.
- Did not touch Slack ingest, free-text, Run, shadow gating, or draft Send.
- Confirmed later tickets did not rewrite the PR-ready helpers (`git blame` still `1adcc21` on those lines).
- Did not rename `handoff_verdict` (plan/ticket vocabulary) or remove `repos=` injection (useful for fakes).

## Concerns

None that fail ticket 03.

`test_blocked_and_delivered_are_sent_to_the_owner_chat_only` now expects `PR ready · https://x/3` (URL extracted from detail) rather than the full detail string — intentional degrade when title/handoff are absent, not a regression.

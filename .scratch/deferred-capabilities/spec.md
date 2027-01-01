# Spec: Deferred capabilities after Tower

**Status:** done (tickets 02 to 19 are built and merged; committed on 2026-12-30 as the record)

Source roadmap: `docs/plans/2026-12-deferred-capabilities-roadmap.md` (settled decisions Q1–Q15). Vocabulary: `CONTEXT.md`. Architecture: ADR 0001 (shared core + stack adapter), ADR 0002 (goal-first; no staged routers).

Ordered delivery: docs honesty → API stack adapter → iOS adapter depth → break-it → stop. Implementation plans and tickets should cover **one capability at a time**, starting with capability 1 after capability 0 is done; do not open the next capability until the prior done-when lines pass.

## Problem Statement

After Autopilot and Tower landed in-tree, several capabilities that real API and iOS runs still need remain absent or half-built: docs still call Autopilot “deferred,” there is no `adapter = "api"` stack adapter for goal-first builds, the iOS adapter lacks first-class build-fingerprint reuse and airtight zero-test failure, and the hub has no break-it pass before contracts leave in-house review. Owners cannot close those gaps from a single ordered, measurable plan without reviving staged pipelines or pulling in parked items (slot pool, auto-merge chains, Codex, second brain).

## Solution

Deliver four ordered capabilities under the existing goal-first harness: (0) make docs match reality so Autopilot/Tower are present and the deferred list is honest; (1) add an API stack adapter with per-run ledger-assigned ports, secrets-by-script-only, redacted localhost prove/checks, and OpenAPI contract-diff that fails undeclared breaking changes; (2) deepen the iOS adapter with content-addressed build fingerprint reuse and airtight “0 tests executed = failure,” keeping design/media/tx gates and refusing a warm slot pool; (3) add one hub break-it pass with dispositions so `spec-check` (or a sibling checker) refuses READY while any finding is undecided. Success is measured by checker exit codes and selftests, not prose.

## User Stories

1. As an owner, I want README and the repo overview to stop listing Autopilot as deferred, so that docs match what is already in-tree.
2. As an owner, I want the deferred list to name only still-parked items (auto-merge chains, break-it until shipped, second brain, Codex adapters, simulator slot pool, hub-level retro), so that I know what is still out.
3. As an owner, I want docs to point at Autopilot/Tower as present with config and `autopilot check` caveats, so that I do not treat them as unfinished productization.
4. As a docs reader, I want deep-dive and ADR docs left alone in the honesty slice, so that a small docs fix does not become a rewrite.
5. As an owner of an HTTP backend repo, I want `adapter = "api"` on the goal-first `/harness:build` path, so that API runs get stack-specific proof without a staged `build-api` router.
6. As a run, I want a per-run dev server on a ledger-assigned port, so that parallel runs never share a default port.
7. As a run, I want the port assignment recorded so a resume can reclaim the same server binding, so that proof against localhost stays stable across sessions.
8. As Autopilot, I want two concurrent API runs to claim different ports from the ledger, so that neither collides or steals the other’s server.
9. As an owner, I want secrets copied or sourced only by script, so that the model never reads the secrets file into context.
10. As a hook/guard consumer, I want the existing secrets deny-list to keep blocking Read/Edit of `.env*` and secrets paths on API runs, so that policy stays one place.
11. As a prover, I want `prove` / `checks` to hit the run’s localhost server, so that live acceptance items can be verified against the worktree under test.
12. As an owner, I want auth material redacted in logs and evidence, so that bearer tokens and secrets never land in verify artifacts or transcripts.
13. As a reviewer of an API run, I want OpenAPI contract-diff against base (or a spec generated from base) to fail the run on undeclared breaking changes, so that silent contract breaks cannot reach draft PR.
14. As a done checker, I want a failed contract-diff to keep `harness done` non-zero, so that a rule that matters is a checker exit code.
15. As an owner, I want API adapter selftests to cover port ledger, secrets-no-read, redacted localhost proof, and contract-diff failure, so that `python3 selftest.py` is the done bar for capability 1.
16. As an owner, I want e2e coverage-map and wip promotion via retro out of the API slice, so that the first real build stays bounded.
17. As an owner, I want full SessionEnd multi-server GC beyond stopping this run’s server out of the API slice, so that lifecycle work does not block the adapter.
18. As an owner, I want staged planner/worker units and SendMessage continuation units from the API deep dive out of scope, so that ADR 0002 stays intact.
19. As an owner of an iOS repo, I want content-addressed build fingerprint reuse on the existing iOS adapter, so that a commit after a build can keep its proof without rebuilding solely because HEAD moved.
20. As a run, I want the fingerprint to cover the built tree (not HEAD alone), so that proof remains valid only when the shipped tree still matches what was built.
21. As a done/checks path, I want fingerprint reuse to be a first-class gate the checker understands, so that reuse is enforceable rather than tribal knowledge.
22. As an owner, I want “0 tests executed = failure” on the iOS adapter path to be airtight in selftests, so that a green empty run cannot pass.
23. As a run, I want existing design, media, and tx gates to keep working after fingerprint work, so that deepening the adapter does not regress current iOS safety.
24. As an owner, I want no warm `.worktrees/slot-NN` simulator slot pool in this slice, so that pool complexity stays deferred.
25. As an owner, I want MobileBuildMCP install/ops beyond `references/ios.md`, OTA/perf skills, and staged PLAN→BATCH routers out of the iOS depth slice, so that scope stays adapter depth only.
26. As a hub owner, I want one break-it pass on a contract after both adapters exist, so that contracts get an adversarial review before they leave in-house care.
27. As a break-it critic, I want owner and partner stances (or one strongest-model critic with two stances), so that “is it true / what breaks?” is covered from both sides.
28. As a hub worker, I want every break-it finding to carry a disposition (fixed, asked, rejected with reason, or handed), so that nothing sits undecided.
29. As a spec gate, I want `spec-check` (or a sibling checker) to refuse READY while any break-it finding is undecided, so that READY means dispositions are complete.
30. As an owner, I want security/privacy/analytics lenses out of the first break-it slice, so that one critic pass ships before lens matrix work.
31. As an owner, I want second brain, review-kit paste packs beyond checker needs, and forcing break-it on every task kind out of this slice, so that break-it stays optional preparation for cross-team contracts.
32. As an owner, I want staged `build-ios` / `build-api` pipelines never revived, so that goal-first remains the only run shape.
33. As an owner, I want auto-merge chains, Codex adapters, second brain, hub-level retro, Herdr, and blueprint adoption items 9–10 to stay non-goals for this work, so that the roadmap stops when capabilities 0–3 are done.
34. As an implementer, I want each capability’s out-of-slice list honored, so that follow-on work needs a new grilling rather than silent backlog growth.
35. As an AFK agent, I want one test seam—checker CLI exit codes under selftests—so that I prove external behavior without new architectural seams.
36. As an owner, I want capability order enforced (0 then 1 then 2 then 3), so that docs honesty and both adapters land before break-it.
37. As an owner, I want the next writing-plans cycle to cover capability 1 only after capability 0, so that plans stay one capability wide.
38. As a plugin maintainer, I want bootstrap/`harness-init` to detect or accept `adapter = "api"` like other adapters, so that target repos can opt in without hand-wiring imports.
39. As a run on the generic adapter, I want unchanged behavior when API/iOS depth ships, so that non-API repos do not pay for unused hooks.
40. As an owner, I want Autopilot/Tower behavior unchanged by this work except where docs honesty renames deferred wording, so that the new capabilities deepen adapters and hub gates only.

## Implementation Decisions

- **Delivery order is load-bearing:** capability 0 (docs honesty), then 1 (API stack adapter), then 2 (iOS adapter depth), then 3 (break-it). Stop when those done-when lines pass or the owner drops one in writing. Do not extend this spec into an unbounded backlog.
- **Architecture stays ADR 0001 + ADR 0002:** deepen stack adapters and checkers under goal-first `/harness:build`; do not revive staged `build-ios` / `build-api` routers or planner/worker SendMessage units from the deep dives.
- **Single test seam:** checker CLI exit codes exercised by selftests (`python3 selftest.py` and module suites). Prefer the existing adapter load path (`adapter(r)` → `adapters.<name>`) and hub `spec-check` over new frameworks.
- **Capability 0 — docs honesty:** Update README and repo overview deferred sections so Autopilot is not listed as deferred; point readers at present Autopilot/Tower with config/`autopilot check` caveats; align the deferred list with still-parked items. No deep-dive rewrites; no new ADRs in this slice.
- **Capability 1 — API stack adapter:** Introduce `adapter = "api"` as a stack adapter for HTTP backends (per-run local server, contract-diff, live prove hooks per glossary). Core continues to call fixed hooks; bootstrap/detect may suggest API when appropriate. Not a port of staged `build-api`.
- **Per-run dev server + port ledger:** Allocate ports from a ledger so parallel runs never share a default; stopping the run’s server is in scope; full multi-server SessionEnd GC beyond that run is out.
- **Secrets:** Scripts copy or source secrets; the model never reads the secrets file. Existing guard deny-list remains authoritative for tool reads.
- **Prove/checks against localhost:** Adapter hooks let `checks` / `prove` target the run’s server; auth is redacted in logs and evidence.
- **OpenAPI contract-diff:** Diff run OpenAPI against base (or a spec generated from base); undeclared breaking changes fail the run / done path. Exact oasdiff invocation is an implementation detail behind the checker.
- **API out of slice:** e2e coverage-map + wip promotion via retro; full SessionEnd multi-server GC; staged planner/worker units; SendMessage continuation units from the API deep dive.
- **Capability 2 — iOS adapter depth:** Extend the existing iOS adapter only. Content-addressed build fingerprint reuse becomes a first-class done/checks concern (HEAD alone is not the fingerprint). Keep design / media / tx gates. No warm slot pool.
- **Zero tests executed:** Strengthen the existing “0 tests ran is a failure” rule on the iOS adapter path until selftests prove it airtight (including test-without-building / executed-count paths already described in iOS references).
- **iOS out of slice:** simulator slot pool; MobileBuildMCP install/ops beyond current iOS references; OTA/perf skills; staged PLAN→BATCH router.
- **Capability 3 — break-it (hub), after 1–2:** Hub runs one break-it pass on a contract (owner + partner stances, or one strongest-model critic with two stances). Every finding gets a disposition. `spec-check` or a sibling checker refuses READY while any finding is undecided. Specs remain in-house for now; this prepares for contracts leaving the hub.
- **Break-it out of slice:** security/privacy/analytics lenses; second brain; review-kit paste packs beyond checker needs; forcing break-it on every task kind.
- **Explicit non-goals for the whole effort:** staged pipelines; simulator slot pool; auto-merge chains (contract fields may remain); Codex adapters (`[ai.*]` may stay reserved); second brain; hub-level retro (repo `/harness:retro` remains); Herdr terminal backend (tmux first); blueprint adoption order items 9–10 as a commitment here.
- **Deep dives are design sources, not verbatim specs:** API and iOS deep dives inform hooks; do not reimplement their staged routers or full script inventories.
- **Relationship docs:** Autopilot/Tower plan’s “still out of scope” still holds except where this work schedules break-it later; blueprint §10 adoption order is historical and may be reordered by pain-first delivery.
- **House rules unchanged:** a rule that matters is a checker that exits non-zero; every change ends with `python3 selftest.py` passing.

## Testing Decisions

- **Good tests** assert external behavior only: CLI exit codes, printed READY/NOT READY or PASS/FAIL lines, and durable disk artifacts (port ledger rows, proof logs with redaction, fingerprint markers, disposition records). They do not assert private helper names, call graphs, or deep-dive script filenames.
- **Primary seam:** checker CLI under selftests — same pattern as existing adapter and hub suites.
- **Modules under test (by capability):**
  - 0: documentation content (manual/review or lightweight assertion if the repo already patterns that); no new production module required.
  - 1: API stack adapter + harness checks/prove/done path for API-configured runs (port ledger, secrets-no-read, redaction, contract-diff failure).
  - 2: iOS adapter + checks/prove/done for fingerprint reuse and zero-tests-executed failure; regression that design/media/tx still gate.
  - 3: hub `spec-check` (or sibling) refusing READY on undecided break-it findings; accepting READY when every finding has a disposition.
- **Prior art:** `tests/test_adapter.py` (detect, prove, 0-tests, known-red), `tests/test_ios.py` (sim/mock/tx/design/media via harness CLI), hub/spec selftests around `spec-check` READY gates, root `selftest.py` discovery including autopilot/tower selftests by path.
- **Done bar per capability:** selftests (and where stated, checkers) prove that capability’s done-when lines; full `python3 selftest.py` green after each capability lands.
- **Fakes over live stacks:** prefer fake servers, fake OpenAPI fixtures, and fake build outputs in-unit; do not require real Xcode clouds or production OpenAPI hosts for the suite to pass.

## Out of Scope

- Staged `build-ios` / `build-api` pipelines and any PLAN→BATCH router revival.
- Simulator slot pool and warm `.worktrees/slot-NN` pools.
- Auto-merge chains (runtime); Codex adapters; second brain (`knowledge/`, intake, brain-eval); hub-level retro aggregate loop; Herdr backend.
- API slice extras: e2e coverage-map + wip promotion via retro; full multi-server SessionEnd GC; staged planner/worker and SendMessage continuation units.
- iOS slice extras: MobileBuildMCP ops beyond current references; OTA/perf skills.
- Break-it slice extras: lenses; forcing break-it on all task kinds; review-kit packs beyond checker needs.
- Rewriting blueprint/deep-dive docs or adding ADRs as part of docs honesty.
- Week schedules, unbounded backlog growth in the roadmap file, and implementing more than one capability inside a single writing-plans doc without owner re-scope.

## Further Notes

- Pain-first (Q1): close these capabilities because they unblock real runs, not for blueprint parity alone.
- Pain surface today treats iOS and API as roughly equal; order still puts API adapter before iOS depth because API is absent while iOS is partial.
- After this spec’s capabilities meet done-when (or an owner drop), further deferred work needs a new grilling + roadmap — do not silently extend the source roadmap.
- Tracker note: published under local-markdown `.scratch/deferred-capabilities/` following existing Tower scratch convention; formal `docs/agents/issue-tracker.md` was not present at publish time.
- Suggested next steps after this spec: capability 0 as a tiny docs change; then `/writing-plans` (or `/to-tickets`) for **capability 1 only**.

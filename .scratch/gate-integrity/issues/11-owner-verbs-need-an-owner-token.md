# 11: Owner verbs need an owner token

**What to build:** Only the owner answers for the owner. `owner go`, `another-round`, `fix`, `wait clear` and recording a Waiver are refused without an Owner token. Tower mints one on a tap; the owner mints one from a terminal that is not the run's session. It also adds one owner verb: accepting a retry-pass that named no test, which today blocks `done` until its row is deleted by hand from `verify/flaky.jsonl`. Stories 20, 35–37.

**Blocked by:** 08

**Status:** done

**Decided by the owner, 2026-12-27:**

- `approve-config` and `approve-contract` need no token. They already refuse inside an agent session, by the same check `owner-token` uses.
- The owner mints, and the run applies. The token holds the owner's words, item and base, and the run cannot change them.
- `redirect`, `stop` and `device-result` need a token too. `rc accept|reject` and plain feedback (`correction`, `change-request`, `plan-defect`) do not.
- Tower has a button for `another-round` and for `wait clear`, and for nothing else.

- [x] An Owner token names one verb and one ticket, is single-use, and expires in 15 minutes
- [x] Each owner verb exits 1 without a valid token and does not change state
- [x] `harness owner-token` refuses inside a run's session
- [x] A Tower tap mints the token and applies the verb in one step
- [x] Lowering a Lane accepts an Owner token
- [x] `harness verify --dismiss` (added by 10) needs an Owner token too. Today it only refuses inside an agent session
- [x] An owner verb accepts a retry-pass that named no test, with the owner's words. It names one row of `verify/flaky.jsonl` (its command and build), needs an Owner token like the others, and is refused for a row that names a test
- [x] An accepted retry-pass keeps its row, marked accepted with the owner's words, and no longer blocks `done`; the handoff and PR body must name its command. Any other nameless retry-pass, a later one of the same command included, still blocks
- [x] `done`'s refusal of a nameless retry-pass names that verb
- [x] Owner token is added to `CONTEXT.md`
- [x] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

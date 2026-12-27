# 11: Owner verbs need an owner token

**What to build:** Only the owner answers for the owner. `owner go`, `another-round`, `fix`, `wait clear` and recording a Waiver are refused without an Owner token. Tower mints one on a tap; the owner mints one from a terminal that is not the run's session. It also adds one owner verb: accepting a retry-pass that named no test, which today blocks `done` until its row is deleted by hand from `verify/flaky.jsonl`. Stories 20, 35–37.

**Blocked by:** 08

**Status:** ready-for-agent

- [ ] An Owner token names one verb and one ticket, is single-use, and expires in 15 minutes
- [ ] Each owner verb exits 1 without a valid token and does not change state
- [ ] `harness owner-token` refuses inside a run's session
- [ ] A Tower tap mints the token and applies the verb in one step
- [ ] Lowering a Lane accepts an Owner token
- [ ] `harness verify --dismiss` (added by 10) needs an Owner token too. Today it only refuses inside an agent session
- [ ] An owner verb accepts a retry-pass that named no test, with the owner's words. It names one row of `verify/flaky.jsonl` (its command and build), needs an Owner token like the others, and is refused for a row that names a test
- [ ] An accepted retry-pass keeps its row, marked accepted with the owner's words, and no longer blocks `done`; the handoff and PR body must name its command. Any other nameless retry-pass, a later one of the same command included, still blocks
- [ ] `done`'s refusal of a nameless retry-pass names that verb
- [ ] Owner token is added to `CONTEXT.md`
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

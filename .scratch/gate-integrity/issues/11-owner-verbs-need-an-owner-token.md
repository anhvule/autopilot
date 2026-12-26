# 11: Owner verbs need an owner token

**What to build:** Only the owner answers for the owner. `owner go`, `another-round`, `fix`, `wait clear` and recording a Waiver are refused without an Owner token. Tower mints one on a tap; the owner mints one from a terminal that is not the run's session. Stories 35–37.

**Blocked by:** 08

**Status:** ready-for-agent

- [ ] An Owner token names one verb and one ticket, is single-use, and expires in 15 minutes
- [ ] Each owner verb exits 1 without a valid token and does not change state
- [ ] `harness owner-token` refuses inside a run's session
- [ ] A Tower tap mints the token and applies the verb in one step
- [ ] Lowering a Lane accepts an Owner token
- [ ] Owner token is added to `CONTEXT.md`
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

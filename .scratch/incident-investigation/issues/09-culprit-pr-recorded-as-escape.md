# 09: Culprit PR recorded as an Escape

**What to build:** When a Diagnosis names a culprit PR that an earlier harness run delivered, the Incident is recorded as owner fix feedback against that run, so its scorecard carries the Escape and the next retro sees it.

**Blocked by:** 02

**Status:** ready-for-agent

- [ ] A culprit PR is matched to its run by branch prefix or ledger; one with no matching run records nothing and says so
- [ ] The fix event lands on the culprit run with the Incident text and a layer, and works after that run was cleaned up
- [ ] The culprit run's scorecard shows the event, and `retro` lists it as an Escape
- [ ] Recording happens once per Incident, even when the gate is resumed
- [ ] Selftests cover a matched and an unmatched culprit; `python3 selftest.py` is green

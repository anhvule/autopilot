# 09: Culprit PR recorded as an Escape

**What to build:** When a Diagnosis names a culprit PR that an earlier harness run delivered, the Incident is recorded as owner fix feedback against that run, so its scorecard carries the Escape and the next retro sees it.

**Blocked by:** 02

**Status:** done

The Diagnosis takes optional `Culprit:` and `Missed by:` lines. `owner <T> go` records the fix event (`skills/build/scripts/escape.py`), once per Incident, and does not reopen the culprit run. The run is found by the PR its state recorded (the run folders are the ledger used; Autopilot's is not read), or by branch when it recorded none. A run an earlier retro covered now comes back when a new escape lands on it. The version is `0.7.27`.

- [x] A culprit PR is matched to its run by branch prefix or ledger; one with no matching run records nothing and says so
- [x] The fix event lands on the culprit run with the Incident text and a layer, and works after that run was cleaned up
- [x] The culprit run's scorecard shows the event, and `retro` lists it as an Escape
- [x] Recording happens once per Incident, even when the gate is resumed
- [x] Selftests cover a matched and an unmatched culprit; `python3 selftest.py` is green — macOS Python 3.12: 854 passed.

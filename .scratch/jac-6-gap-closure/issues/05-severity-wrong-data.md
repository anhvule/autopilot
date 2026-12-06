# 05: Wrong saved or shown data is at least P2

**What to build:** Gap T1 (plan Q8). In JAC-6, both reviewers filed a hint that leads users to save 100× the amount (`1,234.56` → $123,456) as P3 wording polish, so no fix round opened. Add a data-integrity rule to the severity scale in `skills/build/references/run-files.md`: any path where a user following the UI saves or shows a wrong amount, date or record is at least P2. Repeat it in `agents/code-reviewer.md` and `agents/fresh-eyes-reviewer.md`. Add a checker: `review record` refuses a finding below P2 tagged `data-integrity` (add a tags field to the finding format if it has none), and both reviewer files say to tag such findings.

Add a replay fixture: JAC-6 finding R4-F1, scrubbed, as a review record. A selftest says the checker refuses it at P3 and accepts it at P2.

**Blocked by:** None.

**Status:** done

`review record` refuses a finding tagged `data-integrity` whose filed severity is below P2, before the lesson floor can raise it, and writes nothing. Surrounding whitespace on a tag is stripped before that check, and the stored tag is the stripped form. P1 and P2 with that tag are recorded. A missing `tags` field stays optional. `null`, a non-list, or a blank string is a usage error. The scale in `run-files.md` states the rule, and both reviewer files repeat it and say to tag `data-integrity`. The fresh-eyes example leaves `tags` off the copied finding and names the tag only in the rule. The replay fixture is a scrubbed stand-in of JAC-6 R4-F1 (Spendly's review JSON is not in git): the amount hint on `ContentView.swift:69` at `e170d8b`, where following "without separators" turns `1,234.56` into a saved `123456`. It is refused at P3 and accepted at P2. The version is `0.7.4`.

- [x] The scale in `run-files.md` has the data-integrity rule
- [x] Both reviewer agent files repeat it and say to tag `data-integrity`
- [x] `review record` exits non-zero on a `data-integrity` finding filed P3
- [x] The R4-F1 replay fixture is refused at P3 and accepted at P2
- [x] `python3 selftest.py` passes — Linux Python 3.12: 569 passed, 11 failed. The 11 are `test_entry_launcher`, which stop in setUp because this machine has no Python older than 3.11 (ticket 01). `tests/test_review_severity.py`: 7 passed.

# 09: Hub break-it pass with dispositions

**What to build:** Roadmap capability 3. The hub can run one **break-it pass** on a ticket contract: one critic agent, run twice, once from the owner's stance and once from a partner team's stance. Findings go into a `break-it.md` table in the task folder (id, stance, finding, disposition, reason). Every finding needs a **disposition**: fixed, asked, rejected with reason, or handed. `spec-check` refuses READY while any finding is undecided, or rejected without a reason, and accepts READY once all have valid dispositions. Contracts with no break-it record are unaffected.

**Blocked by:** 04 (Contract diff gates done; declared breaks), 06 (iOS: zero or unknown tests fail). This is the roadmap's order (break-it after both adapters), not a code dependency.

**Status:** ready-for-review

- [x] One critic agent definition; the stance is passed in
- [x] `spec-check` exits non-zero on an undecided finding, and on "rejected" without a reason
- [x] `spec-check` accepts READY when every finding has a valid disposition
- [x] A contract with no break-it record is checked exactly as today
- [x] No lenses, second brain or review-kit packs beyond what the checker needs
- [x] Tested through `spec-check` on a hub fixture (test point C)
- [x] `python3 selftest.py` passes

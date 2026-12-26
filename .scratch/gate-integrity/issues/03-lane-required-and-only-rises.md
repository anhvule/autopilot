# 03: Lane required and only rises

**What to build:** A Lane must be decided before review or `done`, and a run cannot lower it. Stories 6–7.

**Blocked by:** 02

**Status:** ready-for-agent

- [ ] `review record`, `review status` and `done` exit 1 with `no Lane decided` when `lane` never ran
- [ ] A second `lane` call that would lower full or escalated to quick is refused and leaves the Lane unchanged
- [ ] A second `lane` call that raises the Lane is accepted and journaled
- [ ] Required reviewers are computed from the stored Lane only
- [ ] Selftests cover each case above; `python3 selftest.py` passes; plugin version bumped

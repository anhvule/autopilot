"""Review rounds: every required reviewer covers HEAD, with no gap in its range."""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

from support import PLUGIN
from test_harness import PASSING_TEST, PR_BODY, LifecycleBase

P2 = {"severity": "P2", "file": "greet.py", "line": 1, "summary": "greet returns the wrong word"}
P3 = {"severity": "P3", "file": "greet.py", "line": 2, "summary": "name the local helper"}


class ReviewRounds(LifecycleBase):
    def base(self):
        return self.r.h("state", "ABC-1", "--get", "base_sha")[1].strip()

    def test_each_reviewer_left_behind_is_named_with_its_range(self):
        r = self.r
        head = self.start()
        base = self.base()
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1)
        self.assertIn(f"fresh is behind: {base[:12]}..{head[:12]}", out)
        r.h("lane", "ABC-1", "--escalate", "second module")
        r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, start=base))
        code, out = r.h("review", "ABC-1", "status")
        self.assertEqual(code, 1)
        self.assertIn(f"code is behind: {base[:12]}..{head[:12]}", out)
        self.assertNotIn("fresh is behind:", out)
        r.h("review", "ABC-1", "record", "--file", r.review("code", head, start=base, n=2))
        r.write("greet.py", 'def greet():\n    return "hi!"\n')
        nxt = r.commit("greet.py", msg="again")
        code, out = r.h("review", "ABC-1", "status")
        self.assertEqual(code, 1)
        self.assertIn(f"fresh is behind: {head[:12]}..{nxt[:12]}", out)
        self.assertIn(f"code is behind: {head[:12]}..{nxt[:12]}", out)

    def test_a_range_with_a_gap_is_refused(self):
        r = self.r
        head = self.start()
        base = self.base()
        code, out = r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, start=head))
        self.assertEqual(code, 1, out)
        self.assertIn(f"must start at the base {base[:12]}", out)
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, start=base))[0], 0)
        r.write("greet.py", 'def greet():\n    return "hi!"\n')
        nxt = r.commit("greet.py", msg="again")
        code, out = r.h("review", "ABC-1", "record", "--file",
                        r.review("fresh", nxt, start=nxt, n=2))
        self.assertEqual(code, 1, out)
        self.assertIn(f"must start at {head[:12]}", out)
        self.assertIn("last covered", out)
        self.assertEqual(r.h("review", "ABC-1", "record", "--file",
                             r.review("fresh", nxt, start=head, n=3))[0], 0)

    def test_a_missing_starting_commit_counts_as_the_whole_diff(self):
        r = self.r
        head = self.start()
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        saved = json.loads((r.run_dir / "reports" / "reviews.json").read_text())
        self.assertNotIn("from", saved[0])
        code, out = r.h("review", "ABC-1", "status")
        self.assertEqual(code, 0, out)
        self.assertNotIn("fresh is behind:", out)
        self.assertIn("ROUND 1", out)

    def test_a_later_review_must_name_the_commit_it_starts_from(self):
        r = self.r
        head = self.start()
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        r.write("greet.py", 'def greet():\n    return "hi!"\n')
        nxt = r.commit("greet.py", msg="again")
        for start in (None, ""):
            code, out = r.h("review", "ABC-1", "record", "--file", r.review("fresh", nxt, n=2, start=start))
            self.assertEqual(code, 1, out)
            self.assertIn(f"`from` must be {head[:12]}", out)
        # An older run folder may hold such a file. It covers nothing, and the chain goes on from before it.
        path = r.run_dir / "reports" / "reviews.json"
        rows = json.loads(path.read_text())
        path.write_text(json.dumps([*rows, {**rows[0], "n": 2, "head": nxt}]))
        self.assertIn(f"fresh is behind: {head[:12]}..{nxt[:12]}", r.h("review", "ABC-1", "status")[1])
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", nxt, n=3, start=head))[0], 0)
        self.assertEqual(r.h("review", "ABC-1", "status")[0], 0)

    def test_one_round_in_each_lane_counts_as_one(self):
        r = self.r
        head = self.start()
        base = self.base()
        r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, start=base))
        card = json.loads(r.h("scorecard", "ABC-1")[1])
        self.assertEqual(card["review_rounds"], 1)
        r.h("lane", "ABC-1", "--escalate", "second module")
        r.h("review", "ABC-1", "record", "--file", r.review("code", head, start=base, n=2))
        card = json.loads(r.h("scorecard", "ABC-1")[1])
        self.assertEqual(card["review_rounds"], 1)
        r.write("greet.py", 'def greet():\n    return "hi!"\n')
        nxt = r.commit("greet.py", msg="again")
        r.h("review", "ABC-1", "record", "--file", r.review("fresh", nxt, start=head, n=3))
        r.h("review", "ABC-1", "record", "--file", r.review("code", nxt, start=head, n=4))
        card = json.loads(r.h("scorecard", "ABC-1")[1])
        self.assertEqual(card["review_rounds"], 2)

    def test_after_a_base_merge_the_next_review_starts_at_the_last_covered_commit(self):
        r = self.r
        head = self.start()
        base = self.base()
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, start=base))[0], 0)
        (r.main / "other.txt").write_text("from main\n")
        r.sh("git", "add", "other.txt", cwd=r.main)
        r.sh("git", "commit", "-q", "-m", "main moves", cwd=r.main)
        r.sh("git", "push", "-q", "origin", "main", cwd=r.main)
        r.sh("git", "-C", str(r.root), "merge", "--no-edit", "origin/main")
        merged = r.sh("git", "-C", str(r.root), "rev-parse", "HEAD")
        tip = r.sh("git", "-C", str(r.root), "rev-parse", "origin/main")
        code, out = r.h("review", "ABC-1", "record", "--file", r.review("fresh", merged, start=tip, n=2))
        self.assertEqual(code, 1, out)
        self.assertIn(head[:12], out)
        self.assertEqual(r.h("review", "ABC-1", "record", "--file",
                             r.review("fresh", merged, start=head, n=3))[0], 0)
        code, out = r.h("review", "ABC-1", "status")
        self.assertEqual(code, 0, out)
        self.assertIn("ROUND 2", out)


class RoundCap(LifecycleBase):
    def base(self):
        return self.r.h("state", "ABC-1", "--get", "base_sha")[1].strip()

    def advance(self, previous, findings=(), n=1):
        r = self.r
        if previous is None:
            head = self.start()
            start = self.base()
        else:
            r.write("greet.py", f'def greet():\n    return "hi{n}"\n')
            head = r.commit("greet.py", msg=f"round {n}")
            start = previous
        code, out = r.h("review", "ABC-1", "record", "--file",
                        r.review("fresh", head, findings, n=n, start=start))
        return code, out, head

    def test_round_three_with_a_p2_waits_and_names_the_repeated_file(self):
        code, _, head = self.advance(None, [P2], n=1)
        self.assertEqual(code, 0)
        code, _, head = self.advance(head, n=2)
        self.assertEqual(code, 0)
        code, out, _ = self.advance(head, [P2], n=3)
        self.assertEqual(code, 3, out)
        self.assertIn("WAITING-OWNER", out)
        self.assertIn("Review round 3", out)
        self.assertIn("R1-F1", out)
        self.assertIn("R3-F1", out)
        self.assertIn("greet.py", out)
        self.assertIn('"waiting": "owner"', self.r.h("state", "ABC-1", "--json")[1])

    def test_a_clean_third_round_does_not_wait(self):
        code, _, head = self.advance(None, n=1)
        code, _, head = self.advance(head, n=2)
        code, out, _ = self.advance(head, n=3)
        self.assertEqual(code, 0, out)
        self.assertNotIn("WAITING-OWNER", out)
        self.assertEqual(json.loads(self.r.h("state", "ABC-1", "--json")[1])["waiting"], "")

    def test_a_p3_does_not_open_the_cap(self):
        code, _, head = self.advance(None, n=1)
        code, _, head = self.advance(head, n=2)
        code, out, _ = self.advance(head, [P3], n=3)
        self.assertEqual(code, 0, out)
        self.assertNotIn("WAITING-OWNER", out)

    def test_one_answer_allows_one_round_and_the_next_open_round_caps_again(self):
        code, _, head = self.advance(None, [P2], n=1)
        code, _, head = self.advance(head, n=2)
        code, out, head = self.advance(head, [P2], n=3)
        self.assertEqual(code, 3, out)
        before = json.loads(self.r.h("scorecard", "ABC-1")[1])
        code, out = self.r.h("owner", "ABC-1", "another-round", "try a smaller split")
        self.assertEqual(code, 0, out)
        self.assertIn("try a smaller split", (self.r.run_dir / "journal.md").read_text())
        card = json.loads(self.r.h("scorecard", "ABC-1")[1])
        self.assertEqual(card["grade"], before["grade"])
        self.assertEqual(card["owner"]["another-round"], 1)
        code, out, head = self.advance(head, [P2], n=4)
        self.assertEqual(code, 3, out)
        self.assertIn("Review round 4", out)
        code, out, _ = self.advance(head, [P2], n=5)
        self.assertEqual(code, 1, out)
        self.assertIn("has not allowed another round", out)

    def test_clearing_the_wait_does_not_lift_the_cap(self):
        code, _, head = self.advance(None, [P2], n=1)
        code, _, head = self.advance(head, n=2)
        self.assertEqual(self.advance(head, [P2], n=3)[0], 3)
        self.assertEqual(self.r.h("wait", "ABC-1", "clear")[0], 0)
        self.assertEqual(json.loads(self.r.h("state", "ABC-1", "--json")[1])["waiting"], "")
        code, out, _ = self.advance(self.r.sh("git", "-C", str(self.r.root), "rev-parse", "HEAD"), [P2], n=4)
        self.assertEqual(code, 1, out)
        self.assertIn("has not allowed another round", out)

    def cap(self):
        """Three quick-lane rounds, the last with a P2 open. Returns the capped HEAD."""
        _, _, head = self.advance(None, [P2], n=1)
        _, _, head = self.advance(head, n=2)
        code, out, head = self.advance(head, [P2], n=3)
        self.assertEqual(code, 3, out)
        return head

    def reject(self, *ids):
        for finding in ids:
            self.assertEqual(self.r.h("review", "ABC-1", "resolve", finding, "--how", "rejected",
                                      "--reason", "wrong", "--note", "not a defect")[0], 0)

    def test_rejecting_the_findings_does_not_lift_the_cap(self):
        r = self.r
        head = self.cap()
        self.reject("R1-F1", "R3-F1")
        self.assertEqual(r.h("wait", "ABC-1", "clear")[0], 0)
        self.assertTrue(r.h("state", "ABC-1", "--get", "review_cap_head")[1].strip())
        code, out = r.h("review", "ABC-1", "status")
        self.assertEqual(code, 1, out)
        self.assertIn("round cap (round 3) is open", out)
        # A clean review of the same commit is not an answer either.
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, n=4, start=head))[0], 0)
        self.deliver(None)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL no owner wait open", out)
        self.assertIn("PASS review covers HEAD, no open P1/P2", out)
        self.assertEqual(out.count("FAIL"), 1, out)
        # The owner's answer, then a round that ends clean, lifts it.
        self.assertEqual(r.h("owner", "ABC-1", "another-round", "fine as it is")[0], 0)
        self.assertIn("has not ended", r.h("done", "ABC-1")[1])
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, n=5, start=head))[0], 0)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)

    def test_an_owner_wait_blocks_done_and_is_not_wiped(self):
        r = self.r
        self.deliver(self.start())
        self.assertEqual(r.h("wait", "ABC-1", "owner", "pick a colour")[0], 3)
        # An unattended question answered by the run must not end the owner's wait.
        r.force_state(unattended="true")
        r.h("clarify", "ABC-1", "ask", "--blocking", "--context", "which unit?", "--options", "A / B")
        r.h("clarify", "ABC-1", "answer", "Q1", "A", "--by", "run", "--source", "session")
        self.assertEqual(r.h("wait", "ABC-1", "clarify", "x")[0], 1)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("waiting on the owner: pick a colour", out)
        self.assertEqual(json.loads(r.h("state", "ABC-1", "--json")[1])["waiting"], "owner")
        r.h("wait", "ABC-1", "clear")
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)

    def test_committing_between_two_reviewers_does_not_hold_the_count(self):
        r = self.r
        head = self.start()
        r.h("lane", "ABC-1", "--escalate", "second module")
        last = {"fresh": self.base(), "code": self.base()}
        codes = []
        for n in range(1, 7):
            kind = "fresh" if n % 2 else "code"
            if n > 1:
                r.write("greet.py", f'def greet():\n    return "hi{n}"\n')
                head = r.commit("greet.py", msg=f"step {n}")
            code, out = r.h("review", "ABC-1", "record", "--file",
                            r.review(kind, head, [P2], n=n, start=last[kind]))
            last[kind] = head
            codes.append(code)
            if n == 4:
                self.assertEqual(json.loads(r.h("scorecard", "ABC-1")[1])["review_rounds"], 2)
        self.assertEqual(codes, [0, 0, 0, 0, 0, 3], out)
        self.assertIn("Review round 3", out)

    def test_the_extra_round_gives_each_reviewer_one_commit(self):
        r = self.r
        head = self.start()
        r.h("lane", "ABC-1", "--escalate", "second module")
        start = self.base()
        for n in range(1, 4):
            if n > 1:
                r.write("greet.py", f'def greet():\n    return "hi{n}"\n')
                start, head = head, r.commit("greet.py", msg=f"round {n}")
            for kind in ("fresh", "code"):
                code, out = r.h("review", "ABC-1", "record", "--file", r.review(kind, head, [P2], n=n, start=start))
        self.assertEqual(code, 3, out)
        r.h("owner", "ABC-1", "another-round", "one more")
        for n, expected in ((4, 0), (5, 1)):
            r.write("greet.py", f'def greet():\n    return "hi{n}"\n')
            start, head = head, r.commit("greet.py", msg=f"round {n}")
            code, out = r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, n=n, start=start))
            self.assertEqual(code, expected, out)
        self.assertIn("allowed one more round", out)

    def test_an_owner_fix_resets_the_count(self):
        code, _, head = self.advance(None, [P2], n=1)
        code, _, head = self.advance(head, n=2)
        self.assertEqual(self.advance(head, [P2], n=3)[0], 3)
        self.assertEqual(self.r.h("owner", "ABC-1", "fix", "the greeting was wrong", "--layer", "review")[0], 0)
        code, out, _ = self.advance(
            self.r.sh("git", "-C", str(self.r.root), "rev-parse", "HEAD"), [P2], n=4)
        self.assertEqual(code, 0, out)
        self.assertNotIn("WAITING-OWNER", out)
        self.assertEqual(self.r.h("state", "ABC-1", "--get", "review_cap_head")[1].strip(), "")
        self.assertEqual(json.loads(self.r.h("state", "ABC-1", "--json")[1])["waiting"], "")

    def test_an_unattended_cap_is_blocked_in_autopilot(self):
        code, _, head = self.advance(None, [P2], n=1)
        self.r.h("state", "ABC-1", "--set", "unattended=true")
        code, _, head = self.advance(head, n=2)
        code, out, _ = self.advance(head, [P2], n=3)
        self.assertEqual(code, 3, out)
        state = json.loads(self.r.h("state", "ABC-1", "--json")[1])
        self.assertEqual(self.r.h("state", "ABC-1", "--get", "unattended")[1].strip(), "true")
        sys.path.insert(0, str(PLUGIN / "autopilot"))
        import autopilot
        reason = state["waiting_reason"]
        rec = {"status": "running", "repo": "demo", "claimed_at": 0}
        events = []
        deps = SimpleNamespace(
            harness_state=lambda path, tid: {
                "done": False, "waiting": "owner", "waiting_reason": reason, "pr": ""},
            terminal=SimpleNamespace(status=lambda tid: "running"),
            now=lambda: 0,
        )
        ledger = autopilot.Ledger(Path("/nonexistent/round-cap.json"))
        ledger.tickets["ABC-1"] = rec
        pilot = autopilot.Pass({"repos": {"demo": {"path": "."}}}, ledger, deps)
        pilot.save = lambda: None
        pilot.event = lambda text, notify=False: events.append(text)
        pilot.watch()
        self.assertEqual(rec["status"], "blocked")
        self.assertIn(reason, rec["detail"])
        self.assertIn(reason, events[0])


class PreExisting(LifecycleBase):
    def base(self):
        return self.r.h("state", "ABC-1", "--get", "base_sha")[1].strip()

    def test_the_tag_is_refused_on_a_changed_line_a_missing_line_or_a_bad_origin(self):
        r = self.r
        head = self.start()
        base = self.base()
        old = {"severity": "P2", "file": "tickets/ABC-1.md", "line": 1,
               "summary": "the contract title is stale", "origin": "pre-existing"}
        changed = {**old, "file": "greet.py", "summary": "greet is new"}
        code, out = r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, [changed], start=base))
        self.assertEqual(code, 1, out)
        self.assertIn("added or changed", out)
        missing = {**old, "line": 9999}
        code, out = r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, [missing], n=2, start=base))
        self.assertEqual(code, 1, out)
        self.assertIn("does not exist at HEAD", out)
        bad = {**old, "origin": "legacy"}
        code, out = r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, [bad], n=3, start=base))
        self.assertEqual(code, 2, out)
        self.assertIn("origin must be new or pre-existing", out)
        self.assertEqual(r.h("review", "ABC-1", "record", "--file",
                             r.review("fresh", head, [old], n=4, start=base))[0], 0)

    def test_a_pre_existing_p1_passes_done_only_when_the_handoff_names_it(self):
        r = self.r
        head = self.start()
        base = self.base()
        findings = [
            {"severity": "P1", "file": "tickets/ABC-1.md", "line": 1,
             "summary": "the contract title predates this change", "origin": "pre-existing"},
            {"severity": "P3", "file": "tickets/ABC-1.md", "line": 2,
             "summary": "the goal line is old wording", "origin": "pre-existing"},
        ]
        self.assertEqual(r.h("review", "ABC-1", "record", "--file",
                             r.review("fresh", head, findings, start=base))[0], 0)
        code, out = r.h("review", "ABC-1", "status")
        self.assertEqual(code, 0, out)
        self.assertNotIn("P1 open", out)
        card = json.loads(r.h("scorecard", "ABC-1")[1])
        self.assertEqual(card["pre_existing"]["fresh"], 2)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                             "--note", "README.md:1")[0], 0)
        body = r.run_dir / "pr-body.md"
        body.write_text(PR_BODY)
        code, out = r.h("pr", "ABC-1", "--title", "ABC-1: greeting", "--body-file", str(body))
        self.assertEqual(code, 1, out)
        self.assertIn("pre-existing R1-F2", out)
        text = PR_BODY.replace("## Notes\nNone.", "## Notes\nR1-F2 is pre-existing wording.")
        body.write_text(text)
        self.assertEqual(r.h("pr", "ABC-1", "--title", "ABC-1: greeting", "--body-file", str(body))[0], 0)
        (r.run_dir / "handoff.md").write_text(
            "# ABC-1 handoff\n\n## Needs you\nNothing needs you. Good to ship.\n\n"
            "## Decided for you\n- Kept the greeting lowercase.\n")
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("R1-F1 is pre-existing", out)
        (r.run_dir / "handoff.md").write_text(
            "# ABC-1 handoff\n\n## Needs you\n"
            "- [risk] R1-F1 the contract title predates this change and still reads wrong\n\n"
            "## Decided for you\n- Kept the greeting lowercase.\n")
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)

    def test_instances_show_in_status_and_one_fix_covers_them(self):
        r = self.r
        head = self.start()
        finding = {"severity": "P2", "file": "greet.py", "line": 1, "summary": "the word is wrong",
                   "instances": [{"file": "other.py", "line": 4}]}
        self.assertEqual(r.h("review", "ABC-1", "record", "--file",
                             r.review("fresh", head, [finding], start=self.base()))[0], 0)
        code, out = r.h("review", "ABC-1", "status")
        self.assertEqual(code, 1, out)
        self.assertIn("R1-F1(P2) other.py:4", out)
        self.assertEqual(r.h("review", "ABC-1", "resolve", "R1-F1", "--how", "fixed")[0], 0)
        code, out = r.h("review", "ABC-1", "status")
        self.assertEqual(code, 0, out)
        self.assertIn("open: none", out)
        self.assertNotIn("other.py:4", out)

    def test_a_pre_existing_p1_does_not_trip_the_round_cap(self):
        r = self.r
        head = self.start()
        base = self.base()
        self.assertEqual(r.h("review", "ABC-1", "record", "--file",
                             r.review("fresh", head, start=base))[0], 0)
        r.write("greet.py", 'def greet():\n    return "hi2"\n')
        second = r.commit("greet.py", msg="round 2")
        self.assertEqual(r.h("review", "ABC-1", "record", "--file",
                             r.review("fresh", second, n=2, start=head))[0], 0)
        r.write("greet.py", 'def greet():\n    return "hi3"\n')
        third = r.commit("greet.py", msg="round 3")
        old = {"severity": "P1", "file": "tickets/ABC-1.md", "line": 1,
               "summary": "the title was already wrong", "origin": "pre-existing"}
        code, out = r.h("review", "ABC-1", "record", "--file",
                        r.review("fresh", third, [old], n=3, start=second))
        self.assertEqual(code, 0, out)
        self.assertNotIn("WAITING-OWNER", out)


class SecurityReview(LifecycleBase):
    def base(self):
        return self.r.h("state", "ABC-1", "--get", "base_sha")[1].strip()

    def record(self, kind, head, start, n=1, findings=()):
        return self.r.h("review", "ABC-1", "record", "--file",
                        self.r.review(kind, head, findings, n=n, start=start))

    def test_a_risk_area_requires_security_in_the_quick_lane(self):
        r = self.r
        head = self.start()
        (r.run_dir / "intent.md").write_text("## Acceptance\n- A1 [unit] greet() returns hi\n\nRisk areas: auth\n")
        self.assertEqual(self.record("fresh", head, self.base())[0], 0)
        code, out = r.h("review", "ABC-1", "status")
        self.assertEqual(code, 1, out)
        self.assertIn("security", out)
        self.assertIn("trigger: risk area auth", out)
        self.assertIn("security is behind", out)
        self.assertEqual(self.record("security", head, self.base(), n=2)[0], 0)
        code, out = r.h("review", "ABC-1", "status")
        self.assertEqual(code, 0, out)
        self.assertIn("security covers HEAD trigger: risk area auth", out)

    def test_a_sensitive_path_requires_security_in_the_quick_lane(self):
        r = self.r
        head = self.start()
        r.write("auth/login.py", "def login():\n    return 'ok'\n")
        head = r.commit("auth/login.py", msg="add login")
        self.assertEqual(self.record("fresh", head, self.base())[0], 0)
        code, out = r.h("review", "ABC-1", "status")
        self.assertEqual(code, 1, out)
        self.assertIn("trigger: sensitive path auth/login.py", out)

    def test_no_trigger_requires_nothing(self):
        r = self.r
        head = self.start()
        self.assertEqual(self.record("fresh", head, self.base())[0], 0)
        code, out = r.h("review", "ABC-1", "status")
        self.assertEqual(code, 0, out)
        self.assertNotIn("security", out)

    def test_a_late_trigger_needs_a_security_review_of_the_whole_diff(self):
        r = self.r
        head = self.start()
        base = self.base()
        self.assertEqual(self.record("fresh", head, base)[0], 0)
        r.write("auth/login.py", "def login():\n    return 'ok'\n")
        second = r.commit("auth/login.py", msg="add login")
        self.assertEqual(self.record("fresh", second, head, n=2)[0], 0)
        code, out = self.record("security", second, head, n=3)
        self.assertEqual(code, 1, out)
        self.assertIn("must start at", out)
        self.assertIn(base[:12], out)
        self.assertEqual(self.record("security", second, base, n=4)[0], 0)
        code, out = r.h("review", "ABC-1", "status")
        self.assertEqual(code, 0, out)
        self.assertIn("security covers HEAD", out)

    def test_a_stale_security_review_fails_done(self):
        r = self.r
        head = self.start()
        base = self.base()
        (r.run_dir / "intent.md").write_text("## Acceptance\n- A1 [unit] greet() returns hi\n\nRisk areas: auth\n")
        self.assertEqual(self.record("fresh", head, base)[0], 0)
        self.assertEqual(self.record("security", head, base, n=2)[0], 0)
        r.write("greet.py", 'def greet():\n    return "hi2"\n')
        second = r.commit("greet.py", msg="change greet")
        self.assertEqual(self.record("fresh", second, head, n=3)[0], 0)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("security is behind", out)
        self.assertIn("trigger: risk area auth", out)

    def test_the_scorecard_counts_security_findings_and_rejections(self):
        r = self.r
        head = self.start()
        (r.run_dir / "intent.md").write_text("## Acceptance\n- A1 [unit] greet() returns hi\n\nRisk areas: auth\n")
        finding = {"severity": "P2", "file": "greet.py", "line": 1,
                   "summary": "anyone can change the greeting"}
        self.assertEqual(self.record("security", head, self.base(), findings=[finding])[0], 0)
        self.assertEqual(r.h("review", "ABC-1", "resolve", "R1-F1", "--how", "rejected",
                             "--reason", "wrong", "--note", "the caller owns the account")[0], 0)
        card = json.loads(r.h("scorecard", "ABC-1")[1])
        self.assertEqual(card["rejections"]["security"]["filed"], 1)
        self.assertEqual(card["rejections"]["security"]["rejected"]["wrong"], 1)

    def test_a_whole_diff_security_review_keeps_the_earlier_rounds(self):
        r = self.r
        head = self.start()
        base = self.base()
        self.assertEqual(self.record("fresh", head, base)[0], 0)
        r.write("greet.py", 'def greet():\n    return "hi2"\n')
        second = r.commit("greet.py", msg="round 2")
        self.assertEqual(self.record("fresh", second, head, n=2)[0], 0)
        r.write("auth/login.py", "def login():\n    return 'ok'\n")
        third = r.commit("auth/login.py", msg="add login")
        self.assertEqual(self.record("fresh", third, second, n=3)[0], 0)
        finding = {"severity": "P2", "file": "auth/login.py", "line": 1, "summary": "login checks nothing"}
        code, out = self.record("security", third, base, n=4, findings=[finding])
        self.assertEqual(code, 3, out)
        self.assertIn("WAITING-OWNER", out)
        card = json.loads(r.h("scorecard", "ABC-1")[1])
        self.assertEqual(card["review_rounds"], 3)

    def test_a_pre_existing_tag_cannot_hide_a_changed_instance_or_an_uncommitted_file(self):
        r = self.r
        head = self.start()
        base = self.base()
        hidden = {"severity": "P2", "file": "tickets/ABC-1.md", "line": 1,
                  "summary": "the title is old", "origin": "pre-existing",
                  "instances": [{"file": "greet.py", "line": 1}]}
        code, out = self.record("fresh", head, base, findings=[hidden])
        self.assertEqual(code, 1, out)
        self.assertIn("added or changed", out)
        r.write("scratch.py", "def scratch():\n    return 1\n")
        loose = {"severity": "P2", "file": "scratch.py", "line": 1,
                 "summary": "scratch is not committed", "origin": "pre-existing"}
        code, out = self.record("fresh", head, base, n=2, findings=[loose])
        self.assertEqual(code, 1, out)
        self.assertIn("does not exist at HEAD", out)


if __name__ == "__main__":
    unittest.main()

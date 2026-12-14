"""Review-and-landing wave 1: round cap, Revert section, finding classes, security review."""
import json
import unittest

from test_harness import HANDOFF, INTENT, PASSING_TEST, PR_BODY, LifecycleBase


class ReviewLanding(LifecycleBase):
    def ready(self, areas="none", full=False):
        r = self.r
        head = self.start()
        intent = INTENT
        if areas != "none":
            intent = intent.replace("- A1 [unit]", f"- A1 [unit, risk:{areas}]")
        (r.run_dir / "intent.md").write_text(f"Risk areas: {areas}\n{intent}")
        if full:
            self.assertEqual(r.h("lane", "ABC-1", "--touches", "auth")[0], 0)
        else:
            self.assertEqual(r.h("lane", "ABC-1")[0], 0)
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        n = 2
        if full:
            for kind in ("plan", "code", "security"):
                self.assertEqual(
                    r.h("review", "ABC-1", "record", "--file", r.review(kind, head, n=n))[0], 0)
                n += 1
        elif areas == "security":
            self.assertEqual(
                r.h("review", "ABC-1", "record", "--file", r.review("security", head, n=n))[0], 0)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                             "--note", "README.md:1")[0], 0)
        (r.run_dir / "handoff.md").write_text(HANDOFF)
        return head

    def pr_raw(self, body_extra=""):
        body = self.r.run_dir / "pr-body.md"
        body.write_text(PR_BODY + body_extra)
        return self.r.h("pr", "ABC-1", "--title", "t", "--body-file", str(body), raw=True)

    def test_revert_section_is_required(self):
        self.ready()
        code, out = self.r.h("risk", "ABC-1")
        risk = out
        code, out = self.pr_raw("\n" + risk + "\n")
        self.assertEqual(code, 1, out)
        self.assertIn("PR body missing `## Revert`", out)
        code, out = self.pr_raw("\n" + risk + "\n## Revert\n\n")
        self.assertEqual(code, 1, out)
        self.assertIn("how-to-undo", out)
        code, out = self.pr_raw(
            "\n" + risk + "\n## Revert\n- Turn off greet_v2, or revert this merge commit.\n")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.r.h("done", "ABC-1")[0], 0)

    def test_fourth_review_round_is_refused(self):
        r = self.r
        head = self.start()
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        for i in range(2):
            r.write("greet.py", f"def greet():\n    return 'hi{i}'\n")
            head = r.commit("greet.py", msg=f"r{i}")
            code, out = r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, n=i + 2))
            self.assertEqual(code, 0, out)
        r.write("greet.py", "def greet():\n    return 'nope'\n")
        head = r.commit("greet.py", msg="r3")
        code, out = r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, n=5))
        self.assertEqual(code, 1, out)
        self.assertIn("review round cap", out)

    def test_open_p3_blocks_done_and_pre_existing_needs_note_prefix(self):
        r = self.r
        head = self.start()
        findings = [{"severity": "P3", "file": "greet.py", "line": 1, "summary": "old bug",
                     "tags": ["pre-existing"]}]
        self.assertEqual(
            r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, findings))[0], 0)
        self.assertEqual(r.h("review", "ABC-1", "status")[0], 1)
        code, out = r.h("review", "ABC-1", "resolve", "R1-F1", "--how", "rejected", "--note", "old")
        self.assertEqual(code, 2, out)
        self.assertIn("pre-existing:", out)
        self.assertEqual(
            r.h("review", "ABC-1", "resolve", "R1-F1", "--how", "rejected",
                "--note", "pre-existing: shipped last week")[0], 0)
        self.assertEqual(r.h("review", "ABC-1", "status")[0], 0)

    def test_full_lane_needs_security_and_scorecard_rounds_to_pass(self):
        self.ready(full=True)
        code, out = self.r.h("risk", "ABC-1")
        body = self.r.run_dir / "pr-body.md"
        body.write_text(PR_BODY + "\n" + out + "\n## Revert\n- Revert this PR's merge commit.\n")
        self.assertEqual(
            self.r.h("pr", "ABC-1", "--title", "t", "--body-file", str(body), raw=True)[0], 0)
        self.assertEqual(self.r.h("done", "ABC-1")[0], 0)
        card = json.loads((self.r.run_dir / "scorecard.json").read_text())
        self.assertEqual(card["rounds_to_pass"], 1)
        self.assertGreaterEqual(card["review_rounds"], 2)

    def test_quick_with_security_area_needs_security_review(self):
        r = self.r
        head = self.start()
        (r.run_dir / "intent.md").write_text(
            "Risk areas: security\n" + INTENT.replace("- A1 [unit]", "- A1 [unit, risk:security]"))
        self.assertEqual(r.h("lane", "ABC-1")[0], 0)
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        code, out = r.h("review", "ABC-1", "status")
        self.assertEqual(code, 1, out)
        self.assertIn("security review must cover HEAD", out)
        self.assertEqual(
            r.h("review", "ABC-1", "record", "--file", r.review("security", head, n=2))[0], 0)
        self.assertEqual(r.h("review", "ABC-1", "status")[0], 0)


if __name__ == "__main__":
    unittest.main()

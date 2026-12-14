"""pr lifecycle 02: the PR body says how hard to read it, and a script decides."""
import json
import unittest

from test_harness import HANDOFF, INTENT, PASSING_TEST, PR_BODY, LifecycleBase


class Risk(LifecycleBase):
    def ready(self, areas="none", touches=None, extra=()):
        r = self.r
        self.start()
        for rel in extra:
            r.write(rel, "x = 1\n")
        head = r.commit(*extra) if extra else r.sh("git", "-C", str(r.root), "rev-parse", "HEAD")
        intent = INTENT
        if areas != "none":
            intent = intent.replace("- A1 [unit]", f"- A1 [unit, risk:{areas}]")
        (r.run_dir / "intent.md").write_text(f"Risk areas: {areas}\n{intent}")
        code, out = r.h("lane", "ABC-1", *(["--touches", touches] if touches else []))
        self.assertEqual(code, 0, out)
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        if touches:
            for n, kind in enumerate(("plan", "code", "security"), 2):
                self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review(kind, head, n=n))[0], 0)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                             "--note", "README.md:1")[0], 0)
        (r.run_dir / "handoff.md").write_text(HANDOFF)

    def pr(self, section):
        body = self.r.run_dir / "pr-body.md"
        revert = "## Revert\n- Revert this PR's merge commit.\n"
        text = PR_BODY + "\n" + section
        if "## Revert" not in text:
            text += "\n" + revert
        body.write_text(text)
        return self.r.h("pr", "ABC-1", "--title", "t", "--body-file", str(body), raw=True)

    def section(self):
        code, out = self.r.h("risk", "ABC-1")
        self.assertEqual(code, 0, out)
        return out

    def assert_done(self):
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)

    def test_quick_without_areas_is_skim(self):
        self.ready()
        section = self.section()
        self.assertEqual(section, "## Risk\nLane: quick\nReview depth: skim\n")
        code, out = self.pr("")
        self.assertEqual(code, 1, out)
        self.assertIn("PR body missing `## Risk`", out)
        code, out = self.pr(section)
        self.assertEqual(code, 0, out)
        self.assert_done()
        card = json.loads((self.r.run_dir / "scorecard.json").read_text())
        self.assertEqual(card["review_depth"], "skim")

    def test_quick_with_an_area_lists_its_files(self):
        self.ready("auth", extra=("login.py",))
        section = self.section()
        self.assertEqual(section, "## Risk\nLane: quick\nRisk area: auth\n"
                                  "Review depth: read the risky files\n- login.py\n")
        for bad, named in ((section.replace("Risk area: auth\n", ""), "Risk area: auth"),
                           (section.replace("Lane: quick\n", ""), "Lane: quick"),
                           (section.replace("- login.py\n", ""), "- login.py"),
                           (section.replace("read the risky files", "skim"), "computed line is"),
                           (section + "**Review depth:** skim\n", "computed line is")):
            code, out = self.pr(bad)
            self.assertEqual(code, 1, out)
            self.assertIn(named, out)
        code, out = self.pr(section)
        self.assertEqual(code, 0, out)
        self.assert_done()

    def test_an_area_no_path_speaks_for_lists_every_file(self):
        self.ready("money")
        self.assertIn("- README.md\n- greet.py\n", self.section())

    def test_full_lane_is_read_the_diff_and_done_rereads_the_body(self):
        self.ready(touches="auth")
        section = self.section()
        self.assertIn("Lane: full\nReview depth: read the diff", section)
        code, out = self.pr(section)
        self.assertEqual(code, 0, out)
        self.assert_done()
        state = json.loads(self.r.gh_state.read_text())
        state["body"] = PR_BODY
        self.r.gh_state.write_text(json.dumps(state))
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("PR body missing `## Risk`", out)

    def test_an_escalated_run_is_read_the_diff(self):
        self.ready()
        self.assertEqual(self.r.h("lane", "ABC-1", "--escalate", "wider than planned")[0], 0)
        self.assertIn("Review depth: read the diff", self.section())


if __name__ == "__main__":
    unittest.main()

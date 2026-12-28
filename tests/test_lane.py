"""Gate integrity 03: a Lane is decided before review or `done`, and a run cannot lower it."""
import unittest

from test_harness import LifecycleBase


class LaneRequired(LifecycleBase):
    def start(self):
        head = super().start()
        self.r.force_state(lane="", lane_reason="")
        return head

    def test_review_and_done_refuse_a_run_that_never_decided_its_lane(self):
        r = self.r
        head = self.start()
        for args in (("review", "ABC-1", "record", "--file", r.review("fresh", head)),
                     ("review", "ABC-1", "status"), ("done", "ABC-1")):
            code, out = r.h(*args)
            self.assertEqual(code, 1, out)
            self.assertIn("no Lane decided", out)
        self.assertFalse((r.run_dir / "reports" / "reviews.json").exists())
        self.assertEqual(r.h("lane", "ABC-1")[0], 0)
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        self.assertNotIn("no Lane decided", r.h("done", "ABC-1")[1])

    def test_a_lane_the_harness_does_not_know_is_undecided(self):
        self.start()
        self.r.force_state(lane="fast")
        self.assertIn("no Lane decided", self.r.h("review", "ABC-1", "status")[1])

    def test_a_scorecard_before_the_lane_counts_no_round(self):
        self.start()
        code, out = self.r.h("scorecard", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn('"review_rounds": 0', out)


class LaneOnlyRises(LifecycleBase):
    def lane(self, *args):
        return self.r.h("lane", "ABC-1", *args)

    def state(self):
        return {k: self.r.h("state", "ABC-1", "--get", k)[1].strip()
                for k in ("lane", "lane_reason", "lane_touches")}

    def test_a_second_call_cannot_lower_a_full_or_escalated_lane(self):
        for args in (("--touches", "migration"), ("--escalate", "a second module")):
            with self.subTest(args):
                self.setUp()
                self.start()
                self.assertEqual(self.lane(*args)[0], 0)
                before = self.state()
                code, out = self.lane("--touches", "ui")
                self.assertEqual(code, 1, out)
                self.assertIn("only rises", out)
                self.assertEqual(self.state(), before)
                self.assertIn("full", before["lane"])

    def test_an_owner_token_lowers_the_lane_once(self):
        self.start()
        self.assertEqual(self.r.token("lane", "quick", "no need")[0], 2)  # it is quick already
        self.lane("--escalate", "a second module")
        self.assertIn("harness owner-token ABC-1 lane quick", self.lane("--touches", "ui")[1])
        self.assertEqual(self.r.token("lane", "quick", "one module after all")[0], 0)
        # The script still decides: what is full by the consequence test stays full, and keeps the token.
        self.assertIn("LANE full", self.lane("--touches", "auth")[1])
        code, out = self.lane("--touches", "ui")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.state()["lane"], self.state()["lane_reason"]),
                         ("quick", "lowered by the owner: one module after all"))
        self.lane("--escalate", "again")
        self.assertEqual(self.lane("--touches", "ui")[0], 1)

    def test_a_second_call_that_raises_the_lane_is_journaled(self):
        self.start()
        self.assertEqual(self.state()["lane"], "quick")
        code, out = self.lane("--touches", "auth")
        self.assertEqual(code, 0, out)
        self.assertIn("LANE full", out)
        self.assertEqual(self.state()["lane"], "full")
        self.assertIn("lane full (touches auth), raised from quick", (self.r.run_dir / "journal.md").read_text())

    def test_a_full_decision_after_an_escalation_keeps_the_escalation(self):
        self.start()
        self.lane("--escalate", "a second module")
        self.assertEqual(self.lane("--touches", "auth")[0], 0)
        self.assertEqual(self.state()["lane_reason"], "escalated: a second module")

    def test_the_raised_lane_decides_who_must_review(self):
        head = self.start()
        self.lane("--touches", "auth")
        self.lane()  # refused
        self.r.h("review", "ABC-1", "record", "--file", self.r.review("fresh", head))
        code, out = self.r.h("review", "ABC-1", "status")
        self.assertEqual(code, 1, out)
        self.assertIn("code is behind", out)


if __name__ == "__main__":
    unittest.main()

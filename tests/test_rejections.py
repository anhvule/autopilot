"""Rejection reasons: wrong, intentional, not-worth-it. An older rejection with none is unknown."""
import json
import unittest

from test_harness import LifecycleBase


class Rejections(LifecycleBase):
    def record(self, n=4):
        head = self.start()
        findings = [{"severity": "P2", "file": "greet.py", "line": i, "summary": f"finding {i}"}
                    for i in range(1, n + 1)]
        code, out = self.r.h("review", "ABC-1", "record", "--file", self.r.review("fresh", head, findings))
        self.assertEqual(code, 0, out)

    def test_each_reason_is_counted_and_a_missing_one_is_refused(self):
        self.record()
        r = self.r
        code, out = r.h("review", "ABC-1", "resolve", "R1-F1", "--how", "fixed", "--reason", "wrong")
        self.assertEqual(code, 2, out)
        self.assertIn("takes no --reason", out)
        self.assertEqual(r.h("review", "ABC-1", "resolve", "R1-F1", "--how", "fixed")[0], 0)
        code, out = r.h("review", "ABC-1", "resolve", "R1-F2", "--how", "rejected", "--note", "not a bug")
        self.assertEqual(code, 2, out)
        self.assertIn("--reason", out)
        code, out = r.h("review", "ABC-1", "resolve", "R1-F2", "--how", "rejected", "--reason", "wrong")
        self.assertEqual(code, 2, out)
        self.assertIn("--note", out)
        for finding, reason in (("R1-F2", "wrong"), ("R1-F3", "intentional"), ("R1-F4", "not-worth-it")):
            code, out = r.h("review", "ABC-1", "resolve", finding, "--how", "rejected",
                            "--reason", reason, "--note", f"because {reason}")
            self.assertEqual(code, 0, out)
            self.assertIn(reason, out)
        card = json.loads(r.h("scorecard", "ABC-1")[1])
        row = card["rejections"]["fresh"]
        self.assertEqual(row["filed"], 4)
        self.assertEqual(row["fixed"], 1)
        self.assertEqual(row["rejected"], {"wrong": 1, "intentional": 1, "not-worth-it": 1, "unknown": 0})

    def test_an_older_rejection_without_a_reason_counts_as_unknown(self):
        self.record(1)
        path = self.r.run_dir / "reports" / "reviews.json"
        reviews = json.loads(path.read_text())
        reviews[0]["findings"][0]["status"] = "rejected"
        reviews[0]["findings"][0]["resolution"] = "noted before reasons existed"
        path.write_text(json.dumps(reviews))
        card = json.loads(self.r.h("scorecard", "ABC-1")[1])
        rejected = card["rejections"]["fresh"]["rejected"]
        self.assertEqual(rejected["unknown"], 1)
        self.assertEqual(rejected["wrong"], 0)
        self.assertEqual(rejected["intentional"], 0)
        self.assertEqual(rejected["not-worth-it"], 0)
        card["delivered"] = "2026-12-14T00:00:00+08:00"
        (self.r.run_dir / "scorecard.json").write_text(json.dumps(card))
        out = self.r.h("scoreboard")[1]
        self.assertIn("fresh filed 1 · fixed 0 · rejected wrong 0 intentional 0 not-worth-it 0 unknown 1", out)


if __name__ == "__main__":
    unittest.main()

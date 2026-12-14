"""Wrong saved or shown data is at least P2 (JAC-6 gap closure ticket 05).

The R4-F1 fixture is a scrubbed stand-in. Spendly's review JSON is not in git.
It is the amount hint on ContentView.swift:69 at e170d8b: following "without
separators" turns 1,234.56 into a saved 123456.
"""
import json
import unittest
from pathlib import Path

from support import PLUGIN, Repo

R4_F1 = Path(__file__).resolve().parent / "fixtures" / "reviews" / "jac-6-r4-f1.json"


class DataIntegritySeverity(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        code, out = self.r.h("init", "abc-1")
        self.assertEqual(code, 0, out)
        self.head = self.r.sh("git", "-C", str(self.r.root), "rev-parse", "HEAD")

    def record(self, data, name="replay.json"):
        path = self.r.run_dir / "reports" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
        return self.r.h("review", "ABC-1", "record", "--file", str(path))

    def replay(self, severity, name="replay.json"):
        data = json.loads(R4_F1.read_text())
        data["head"] = self.head
        data["findings"][0]["severity"] = severity
        return self.record(data, name)

    def test_r4_f1_replay_is_refused_at_p3_and_accepted_at_p2(self):
        text = R4_F1.read_text()
        self.assertNotRegex(text, r"/Users/|/home/|\\Users\\")
        for name in ("jackle", "jale", "Jack Le"):
            self.assertNotIn(name.lower(), text.lower())
        finding = json.loads(text)["findings"][0]
        self.assertEqual(finding["severity"], "P3")
        self.assertEqual(finding["tags"], ["important", "data-integrity"])
        self.assertIn("1,234.56", finding["summary"])
        self.assertIn("123456", finding["summary"])
        self.assertEqual(finding["file"], "Spendly/ContentView.swift")
        self.assertEqual(finding["line"], 69)

        code, out = self.replay("P3", "r4-f1-p3.json")
        self.assertEqual(code, 1, out)
        self.assertIn("data-integrity", out)
        self.assertIn("at least P2", out)
        self.assertFalse((self.r.run_dir / "reports" / "reviews.json").exists())

        code, out = self.replay("P2", "r4-f1-p2.json")
        self.assertEqual(code, 0, out)
        self.assertIn("RECORDED", out)
        saved = json.loads((self.r.run_dir / "reports" / "reviews.json").read_text())
        stored = saved[0]["findings"][0]
        self.assertEqual(stored["severity"], "P2")
        self.assertEqual(stored["id"], "R1-F1")
        self.assertIn("data-integrity", stored["tags"])
        self.assertIn("1,234.56", stored["summary"])

    def test_a_learned_check_does_not_let_a_data_integrity_p3_through(self):
        data = json.loads(R4_F1.read_text())
        data["head"] = self.head
        data["findings"][0]["check"] = "RC-1"
        code, out = self.record(data, "r4-f1-check.json")
        self.assertEqual(code, 1, out)
        self.assertIn("data-integrity", out)
        self.assertNotIn("LESSON FLOOR", out)
        self.assertFalse((self.r.run_dir / "reports" / "reviews.json").exists())

    def test_p1_data_integrity_is_accepted_and_a_class_tagged_p3_records(self):
        code, out = self.replay("P1", "r4-f1-p1.json")
        self.assertEqual(code, 0, out)
        saved = json.loads((self.r.run_dir / "reports" / "reviews.json").read_text())
        self.assertEqual(saved[0]["findings"][0]["severity"], "P1")

        code, out = self.record({
            "kind": "fresh", "head": self.head,
            "findings": [{"severity": "P3", "file": "greet.py", "line": 1,
                          "summary": "wording polish", "tags": ["nit"]}],
        }, "nit.json")
        self.assertEqual(code, 0, out)
        self.assertIn("P3=1", out)
        self.assertNotIn("data-integrity", out)

        code, out = self.record({
            "kind": "fresh", "head": self.head,
            "findings": [{"severity": "P3", "file": "greet.py", "line": 1,
                          "summary": "wording polish"}],
        }, "untagged.json")
        self.assertEqual(code, 2, out)
        self.assertIn("exactly one of tags", out)

    def test_tags_must_be_a_list_of_strings(self):
        data = json.loads(R4_F1.read_text())
        data["head"] = self.head
        data["findings"][0]["tags"] = "data-integrity"
        code, out = self.record(data, "bad-tags.json")
        self.assertEqual(code, 2, out)
        self.assertIn("non-empty strings", out)
        self.assertFalse((self.r.run_dir / "reports" / "reviews.json").exists())

    def test_null_or_blank_tags_are_a_usage_error(self):
        for tags, name in ((None, "null-tags.json"), ([""], "blank-tag.json"), (["  "], "space-tag.json")):
            data = {
                "kind": "fresh", "head": self.head,
                "findings": [{"severity": "P3", "file": "greet.py", "line": 1,
                              "summary": "wording polish", "tags": tags if tags is not None else ["nit"]}],
            }
            if tags is None:
                data["findings"][0]["tags"] = None
            code, out = self.record(data, name)
            self.assertEqual(code, 2, out)
            self.assertIn("non-empty strings", out)
            self.assertFalse((self.r.run_dir / "reports" / "reviews.json").exists())

    def test_a_padded_data_integrity_tag_is_still_refused_at_p3(self):
        data = json.loads(R4_F1.read_text())
        data["head"] = self.head
        data["findings"][0]["tags"] = [" important ", " data-integrity "]
        code, out = self.record(data, "padded.json")
        self.assertEqual(code, 1, out)
        self.assertIn("data-integrity", out)
        self.assertFalse((self.r.run_dir / "reports" / "reviews.json").exists())

        data["findings"][0]["severity"] = "P2"
        code, out = self.record(data, "padded-p2.json")
        self.assertEqual(code, 0, out)
        saved = json.loads((self.r.run_dir / "reports" / "reviews.json").read_text())
        self.assertEqual(saved[0]["findings"][0]["tags"], ["important", "data-integrity"])

    def test_reviewer_instructions_state_the_data_integrity_floor(self):
        run_files = (PLUGIN / "skills" / "build" / "references" / "run-files.md").read_text()
        code = (PLUGIN / "agents" / "code-reviewer.md").read_text()
        fresh = (PLUGIN / "agents" / "fresh-eyes-reviewer.md").read_text()
        security = (PLUGIN / "agents" / "security-reviewer.md").read_text()
        rule = "a user following the UI saves or shows a wrong amount, date or record is at least P2"
        for text in (run_files, code, fresh):
            self.assertIn(rule, text)
            self.assertIn("data-integrity", text)
        self.assertIn('"tags"', run_files)
        self.assertIn("important", fresh)
        self.assertIn('"kind": "security"', security)
        self.assertIn("tagged `data-integrity`", fresh)

import json
import re
import unittest
from pathlib import Path

from support import Repo
from test_harness import LifecycleBase


def fake_run(main: Path, ticket: str, **card):
    d = main / "task" / "_archive" / ticket
    d.mkdir(parents=True, exist_ok=True)
    (d / "state.yaml").write_text(f"ticket: {ticket}\nstatus: cleaned\n")
    base = {"ticket": ticket, "version": "0.7.0+abc", "grade": "A", "delivered": "2026-11-01T10:00:00+00:00",
            "hours_to_pr": 1.0, "owner": {}, "needs_you": {}, "escapes": [], "not_verified": 0, "known_red": [],
            "checks_fired": [], "tokens": "unknown"}
    (d / "scorecard.json").write_text(json.dumps({**base, **card}))


class Scorecard(LifecycleBase):
    def test_done_writes_a_scorecard_and_owner_events_grade_it(self):
        r = self.r
        head = self.start()
        r.h("lane", "ABC-1")
        self.deliver(head)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("scorecard grade A", out)
        card = json.loads((r.run_dir / "scorecard.json").read_text())
        self.assertEqual((card["items"], card["proven"], card["review_rounds"], card["lane"]), (2, 2, 1, "quick"))
        self.assertEqual(card["tokens"], "unknown")
        self.assertIsInstance(card["hours_to_pr"], float)
        self.assertEqual(r.owner("fix", "fee rounds wrong")[0], 2)  # an escape needs its layer
        self.assertIn("grade now C", r.owner("fix", "fee rounds wrong", "--layer", "review")[1])
        self.assertIn("status: work", r.h("state", "ABC-1")[1])  # the fix round is an active run again
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("fix 1: no Reproduction proof", out)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--reproduction", "--result", "not-verified",
                             "--note", "rounding is the bank's")[0], 0)
        said = "- The Reproduction of fix 1 is not-verified: rounding is the bank's\n"
        body, handoff = r.run_dir / "pr-body.md", r.run_dir / "handoff.md"
        body.write_text(body.read_text().replace("\n## Notes", f"{said}\n## Notes"))
        handoff.write_text(handoff.read_text() + said)
        self.assertEqual(r.h("pr", "ABC-1", "--title", "t", "--body-file", str(body))[0], 0)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("grade now D", r.owner("fix", "again", "--layer", "verify")[1])
        # owner events still land after cleanup archives the run
        gh = json.loads(r.gh_state.read_text())
        r.gh_state.write_text(json.dumps({**gh, "state": "MERGED"}))
        self.assertEqual(r.h("cleanup", "ABC-1")[0], 0)
        self.assertEqual(r.h("owner", "ABC-1", "change-request", "also show the unit")[0], 0)
        card = json.loads((r.main / "task" / "_archive" / "ABC-1" / "scorecard.json").read_text())
        self.assertEqual(card["owner"], {"fix": 2, "correction": 0, "change-request": 1, "plan-defect": 0})
        self.assertEqual(len(card["escapes"]), 2)

    def test_one_correction_is_grade_b(self):
        self.start()
        self.assertIn("grade now B", self.r.h("owner", "ABC-1", "correction", "renamed var", "--layer", "review")[1])

    def test_tokens_come_from_the_runs_sessions_deduped(self):
        r = self.r
        self.start()
        folder = Path(r.env["HARNESS_TRANSCRIPTS"]) / re.sub(r"[^A-Za-z0-9]", "-", str(r.main))
        (folder / "s1" / "subagents").mkdir(parents=True)
        msg = lambda mid, out: json.dumps({"message": {"id": mid, "usage": {  # noqa: E731
            "input_tokens": 10, "output_tokens": out, "cache_read_input_tokens": 100}}})
        (folder / "s1.jsonl").write_text("\n".join([
            json.dumps({"message": {"role": "user", "content": "/build ABC-1 --unattended"}}),
            msg("m1", 5), msg("m1", 5), msg("m2", 7)]))
        (folder / "s1" / "subagents" / "a.jsonl").write_text(msg("m3", 20))
        (folder / "other.jsonl").write_text(msg("m9", 999))
        card = json.loads(r.h("scorecard", "ABC-1")[1])
        all_of_it = {"input": 30, "output": 32, "cache_read": 300, "cache_write": 0}
        session = {"input": 20, "output": 12, "cache_read": 200, "cache_write": 0}
        aside = {"input": 10, "output": 20, "cache_read": 100, "cache_write": 0}
        self.assertEqual(card["tokens"], {**all_of_it, "sessions": 1,  # these messages say no time and no model
                                          "by_stretch": {"other": all_of_it}, "by_day": {"unknown": all_of_it},
                                          "by_model": {"unknown": {"session": session, "subagents": aside}}})


class Scoreboard(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        self.main = self.r.main

    def test_retro_due_after_five_runs_and_board_shows_escapes_and_fires(self):
        for i in range(4):
            fake_run(self.main, f"ABC-{10 + i}", checks_fired=["RC-1"] if i == 0 else [])
        self.assertIn("retro not due", self.r.h("retro", "status")[1])
        fake_run(self.main, "ABC-20", grade="C", escapes=[{"kind": "fix", "text": "double submit", "layer": "review"}])
        self.assertIn("RETRO DUE: 5 finished runs", self.r.h("retro", "status")[1])
        out = self.r.h("scoreboard")[1]
        self.assertIn("5 runs · grades AAAAC", out)
        self.assertIn("ESCAPE ABC-20 fix missed by review: double submit", out)
        self.assertIn("RC-1 fired in 1 of 5 runs", out)
        self.assertIn("verified 0 · unverified 5 · overstated 0", out)  # none of them has the key

    def test_the_board_counts_verified_runs_apart(self):
        said = {"kind": "proof", "what": "A1", "why": "exit 1", "head": "a" * 40, "layer": "run", "at": "x"}
        fake_run(self.main, "ABC-1", evidence="verification", overstated=[said])
        fake_run(self.main, "ABC-2", evidence="run")
        fake_run(self.main, "ABC-3", evidence="no PR")
        out = self.r.h("scoreboard")[1]
        self.assertIn("verified 1 · unverified 1 · no PR to verify 1 · overstated 1", out)
        self.assertIn("OVERSTATED ABC-1 proof A1 at aaaaaaaaaaaa: exit 1", out)
        self.assertIn("escapes 0", out)

    def test_an_older_scorecard_is_read_under_todays_keys(self):
        """0.7.66 and older wrote `lesson_floor_raises`. The file itself is left as it is."""
        fake_run(self.main, "ABC-1", lesson_floor_raises=2)
        fake_run(self.main, "ABC-2", review_check_raises=1)
        saved = self.main / "task" / "_archive" / "ABC-1" / "scorecard.json"
        before = saved.read_text()
        code, out = self.r.h("scoreboard", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual({c["ticket"]: c["review_check_raises"] for c in json.loads(out)}, {"ABC-1": 2, "ABC-2": 1})
        self.assertNotIn("lesson_floor_raises", out)
        self.assertEqual(saved.read_text(), before)


class Retro(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        for i in range(5):
            fake_run(self.r.main, f"ABC-{i + 1}")
        self.before = int(re.search(r"PROSE (\d+)", self.r.h("retro", "size")[1]).group(1))

    def record(self, **data):
        p = Path(self.r.tmp.name) / "retro.json"
        p.write_text(json.dumps({"bytes_before": self.before, **data}))
        return self.r.h("retro", "record", "--file", str(p))

    def test_rules(self):
        cases = [
            ({"bytes_before": None}, "bytes_before is required"),
            ({"candidates": [{"id": "C1", "kind": "core", "decision": "APPLY"}]}, "never applied by a retro"),
            ({"candidates": [{"id": "C1", "kind": "check", "decision": "APPLY", "fired_on_escape": True, "misfires": 1}]},
             "replay fired on its escape with 0 misfires"),
            ({"candidates": [{"id": "C1", "kind": "prose", "decision": "APPLY", "signal_runs": ["ABC-1"]}]},
             "after two runs show a named signal"),
            ({"candidates": [{"id": f"C{i}", "kind": "check", "decision": "RETIRE", "check": f"RC-{i}"}
                             for i in range(2, 6)]}, "at most 3 checks retire per week"),
        ]
        for data, expect in cases:
            with self.subTest(expect=expect):
                code, out = self.record(**data)
                self.assertEqual(code, 1, out)
                self.assertIn(expect, out)

    def test_prose_growth_is_refused(self):
        (self.r.main / ".harness" / "conventions.md").write_text("A new rule that adds bytes.\n" * 3)
        code, out = self.record()
        self.assertEqual(code, 1)
        self.assertIn("prose grew", out)

    def test_review_check_rows_do_not_count_as_prose(self):
        rc = self.r.main / ".harness" / "review-checks.md"
        rc.write_text(rc.read_text() + "### RC-2 Double submit\nTrigger: a new POST\nCheck: idempotency key.\n")
        self.assertIn(f"PROSE {self.before} bytes", self.r.h("retro", "size")[1])

    def test_a_valid_retro_covers_its_runs_and_writes_proposals(self):
        fake_run(self.r.main, "ABC-9", checks_fired=["RC-1"])
        code, out = self.record(candidates=[
            {"id": "C1", "kind": "check", "decision": "APPLY", "fired_on_escape": True, "misfires": 0},
            {"id": "C2", "kind": "core", "decision": "PROPOSE", "escape": "ABC-3 fix", "change": "gate X", "why": "y"},
            {"id": "C3", "kind": "check", "decision": "RETIRE", "check": "RC-1"}])
        self.assertEqual(code, 1)
        self.assertIn("RC-1 fired 1 time(s)", out)
        code, out = self.record(candidates=[
            {"id": "C1", "kind": "check", "decision": "APPLY", "fired_on_escape": True, "misfires": 0},
            {"id": "C2", "kind": "core", "decision": "PROPOSE", "escape": "ABC-3 fix", "change": "gate X", "why": "y"}])
        self.assertEqual(code, 0, out)
        self.assertIn("PROPOSALS →", out)
        self.assertEqual(len(list((self.r.main / ".harness" / "retro").glob("proposals-*.md"))), 1)
        self.assertIn("0 finished run(s) since the last retro", self.r.h("retro", "status")[1])


if __name__ == "__main__":
    unittest.main()

"""Where a run's tokens went, on its Scorecard, and the scoreboard's blocks that read it beside how good the runs were."""
import datetime as dt
import json
import re
import sys
import unittest
from pathlib import Path

from support import HARNESS
from test_harness import NONE_INTENT, LifecycleBase
from test_learn import fake_run
from test_verifier_reviews import Claimed

sys.path.insert(0, str(HARNESS.parent))
import token_use  # noqa: E402

BEGAN = dt.datetime(2026, 12, 1, 10, 0, tzinfo=dt.timezone.utc)
OPUS, SONNET = "claude-opus-5-6", "claude-sonnet-5-6"
NAMES = ("input", "output", "cache_read", "cache_write")


def at(minute: float) -> str:
    return (BEGAN + dt.timedelta(minutes=minute)).isoformat()


def counts(output: int, **more) -> dict:
    return {**dict.fromkeys(NAMES, 0), "output": output, **more}


class Parts(LifecycleBase):
    """One run with a known clock: Lane at 5, intent at 10, reviews of commits made at 20 and 40, claim at 60."""

    def setUp(self):
        super().setUp()
        self.r.env["TZ"] = "UTC"
        self.messages: list[dict] = []

    def commit_at(self, minute, rel) -> str:
        self.r.env["GIT_COMMITTER_DATE"] = at(minute)
        self.r.write(rel, f"{rel}\n")
        head = self.r.commit(rel)
        del self.r.env["GIT_COMMITTER_DATE"]
        return head

    def journal(self, *lines):
        (self.r.run_dir / "journal.md").write_text("".join(f"- {at(m)} **{kind}** {text}\n" for m, kind, text in lines))

    def reviews(self, *rows):
        (self.r.run_dir / "reports" / "reviews.json").write_text(json.dumps(
            [{"n": n, "kind": kind, "head": head, "at": at(m), "findings": list(findings)}
             for n, (m, kind, head, *findings) in enumerate(rows, 1)]))

    def says(self, when, output, model=OPUS, aside=False):
        """One message of the run's session, or of one of its subagents, that used this many output tokens."""
        name = f"m{len(self.messages)}"
        usage = {"input_tokens": 0, "output_tokens": output, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 10}
        row = {"message": {"id": name, "model": model, "usage": usage}, "aside": aside}
        self.messages.append(row if when is None else {**row, "timestamp": when if isinstance(when, str) else at(when)})

    def card(self) -> dict:
        folder = Path(self.r.env["HARNESS_TRANSCRIPTS"]) / re.sub(r"[^A-Za-z0-9]", "-", str(self.r.main))
        (folder / "s1" / "subagents").mkdir(parents=True, exist_ok=True)
        lines = {aside: [json.dumps(m) for m in self.messages if m["aside"] == aside] for aside in (False, True)}
        ask = json.dumps({"message": {"role": "user", "content": "/harness:build ABC-1"}})
        (folder / "s1.jsonl").write_text("\n".join([ask, *lines[False]]))
        (folder / "s1" / "subagents" / "a.jsonl").write_text("\n".join(lines[True]))
        code, out = self.r.h("scorecard", "ABC-1")
        self.assertEqual(code, 0, out)
        return json.loads(out)

    def stretches(self) -> dict:
        tokens = self.card()["tokens"]
        for name in NAMES:
            self.assertEqual(sum(part[name] for part in tokens["by_stretch"].values()), tokens[name], name)
        return {name: part["output"] for name, part in tokens["by_stretch"].items()}

    def two_rounds(self):
        self.start()
        one, two = self.commit_at(20, "a.py"), self.commit_at(40, "b.py")
        self.journal((0, "started", "worktree"), (5, "decided", "lane quick (small)"), (10, "decided", "intent accepted"),
                     (60, "shipped", "done checker passed: claimed done"))
        self.reviews((30, "fresh", one), (50, "fresh", two))
        self.says(1, 1)
        self.says(6, 2)
        self.says(11, 4)
        self.says(21, 8)
        self.says(22, 16, SONNET, aside=True)
        self.says(31, 32)
        self.says(41, 64, SONNET, aside=True)
        self.says(51, 128)
        self.says(61, 256)
        self.says(None, 512)

    def test_two_review_rounds_and_a_fix_round_are_told_apart_and_add_up(self):
        self.two_rounds()
        self.assertEqual(self.stretches(), {
            "before_lane": 1, "planning": 2, "building": 4, "review_1": 24, "fix_1": 32, "review_2": 64, "proving": 128,
            "after_claim": 256, "other": 512})

    def test_the_models_are_told_apart_and_the_session_from_its_subagents(self):
        self.two_rounds()
        self.says(62, 1024, SONNET)
        found = self.card()["tokens"]["by_model"]
        self.assertEqual({model: {who: part["output"] for who, part in row.items()} for model, row in found.items()},
                         {OPUS: {"session": 943}, SONNET: {"session": 1024, "subagents": 80}})
        self.assertEqual(found[SONNET]["subagents"], counts(80, cache_read=2000, cache_write=20))

    def test_a_message_that_names_no_model_is_unknown(self):
        self.start()
        self.says(1, 5, model=None)
        self.assertEqual(list(self.card()["tokens"]["by_model"]), ["unknown"])

    def test_code_and_fresh_are_one_round_also_with_a_commit_in_between(self):
        self.two_rounds()
        one, between, two = (self.commit_at(m, f"{m}.py") for m in (20, 26, 40))
        self.reviews((25, "code", one), (30, "fresh", between), (45, "code", two), (50, "fresh", two))
        self.says(26, 2048)
        found = self.stretches()
        self.assertEqual((found["review_1"], found["review_2"]), (2048 + 24, 64))
        self.assertNotIn("review_3", found)

    def test_what_the_record_cannot_tell_apart_is_other(self):
        self.two_rounds()
        journal = self.r.run_dir / "journal.md"
        journal.write_text(journal.read_text().replace("intent accepted", "-"))  # a run from before it was journaled
        found = self.stretches()
        self.assertEqual((found["other"], "planning" in found, "building" in found), (512 + 2 + 4, False, False))
        self.assertEqual(found["review_1"], 24)

    def test_a_reviewed_commit_that_is_gone_does_not_say_when_its_round_began(self):
        self.two_rounds()
        rows = self.r.run_dir / "reports" / "reviews.json"
        first = json.loads(rows.read_text())[0]["head"]
        rows.write_text(rows.read_text().replace(first, "d" * 40))
        found = self.stretches()
        self.assertEqual(found["other"], 512 + 4 + 24)
        self.assertEqual((found["planning"], found["fix_1"], found["review_2"]), (2, 32, 64))

    def test_a_last_round_with_an_open_p1_is_followed_by_a_fix(self):
        self.two_rounds()
        rows = json.loads((self.r.run_dir / "reports" / "reviews.json").read_text())
        rows[1]["findings"] = [{"id": "R2-F1", "severity": "P1", "status": "open"}]
        (self.r.run_dir / "reports" / "reviews.json").write_text(json.dumps(rows))
        self.assertEqual(self.stretches()["fix_2"], 128)

    def test_an_investigation_that_builds_nothing_planned_until_its_claim(self):
        self.start()
        self.r.force_state(kind="investigate", lane="full", started=at(0), closed_verdict="by-design", status="delivered",
                           claimed=at(60), delivered=at(60))
        self.journal((0, "started", "worktree"), (60, "shipped", "done checker passed: Verdict by-design, no PR"))
        self.says(1, 1)
        self.says(61, 2)
        self.assertEqual(self.stretches(), {"planning": 1, "after_claim": 2})
        self.assertEqual(self.card()["kind"], "investigation")

    def test_intent_says_once_when_the_planning_ended(self):
        self.start()
        (self.r.run_dir / "intent.md").write_text(NONE_INTENT)
        for _ in range(2):
            self.assertEqual(self.r.h("intent", "ABC-1")[0], 0)
        self.assertEqual((self.r.run_dir / "journal.md").read_text().count("**decided** intent accepted"), 1)
        self.assertEqual(self.card()["kind"], "quick")

    def test_the_days_are_local_and_split_at_each_midnight(self):
        self.start()
        self.r.env["TZ"] = "Asia/Tokyo"  # its midnight is 15:00 UTC
        for when, output in (("2026-12-01T14:59:59.900Z", 1), ("2026-12-01T15:00:00.100Z", 2), ("2026-12-02T14:59:00Z", 4),
                             ("2026-12-02T15:01:00Z", 8)):
            self.says(when, output)
        found = self.card()["tokens"]["by_day"]
        self.assertEqual({day: part["output"] for day, part in found.items()},
                         {"2026-12-01": 1, "2026-12-02": 6, "2026-12-03": 8})

    def test_the_ledger_says_whether_the_run_was_warned_or_stopped(self):
        self.start()
        self.assertFalse({"cap_warned", "cap_stopped"} & set(self.card()))
        home = Path(self.r.env["HARNESS_HOME"]) / "autopilot"
        home.mkdir(parents=True)
        (home / "config.toml").write_text(f'[repos.demo]\npath = "{self.r.main}"\n[repos.else]\npath = "/else"\n')

        def told(**rec):
            (home / "ledger.json").write_text(json.dumps({"tickets": {"ABC-1": {"repo": "demo", "status": "running", **rec}}}))
            card = self.card()
            return card.get("cap_warned"), card.get("cap_stopped")
        self.assertEqual(told(), (None, None))
        self.assertEqual(told(capped={"tokens": 5}), (None, True))
        self.assertEqual(told(warned={"tokens": 5}), (True, None))
        self.assertEqual(told(repo="else", capped={"tokens": 5}), (None, None))  # the same id in another repo
        (home / "ledger.json").write_text("{")
        self.assertFalse({"cap_warned", "cap_stopped"} & set(self.card()))


class Claims(Claimed):
    def test_a_head_the_verifier_passed_counts_and_one_it_sent_back_does_not(self):
        self.claim()
        self.assertEqual(self.card()["claims"], {"checked": 0, "verified_first": 0})
        self.push("broken")
        self.fails("test")
        self.assertEqual(self.card()["claims"], {"checked": 1, "verified_first": 0})
        self.r.sh("git", "-C", str(self.r.root), "rm", "-q", "broken")
        self.push("fixed.py")
        self.reclaim()
        self.passes()
        self.assertEqual(self.card()["claims"], {"checked": 2, "verified_first": 1})

    def test_a_reviewer_that_crashed_says_nothing_about_the_claim(self):
        self.claim()
        self.says(fresh={"stdout": "done", "exit": 1})
        self.fails("it exited 1")
        self.assertEqual(self.card()["claims"], {"checked": 0, "verified_first": 0})

    def test_a_stale_base_says_nothing_about_the_claim(self):
        rows = [{"result": "fail", "problems": ["stale base: origin/main moved 1 commit and changed files this run changed: a"]}]
        self.assertEqual(token_use.claims(rows), {"checked": 0, "verified_first": 0})

    def test_what_the_verifiers_reviews_used_has_its_day(self):
        self.claim()
        self.passes()
        [(day, used)] = self.card()["verifier_reviews"]["by_day"].items()
        self.assertEqual(day, dt.date.today().isoformat())
        self.assertEqual(used, {"input": 10, "output": 20, "cache_read": 30, "cache_write": 40, "reviews": 1, "uncounted": 0})


def tokens(**stretches) -> dict:
    """A Scorecard's tokens with these output tokens in each stretch."""
    return {**counts(sum(stretches.values())), "sessions": 1,
            "by_stretch": {name: counts(n) for name, n in stretches.items()}, "by_model": {}, "by_day": {}}


class Board(LifecycleBase):
    def six(self):
        """Four quick runs and two full ones. One quick run is from before this ticket, one is not verified."""
        ok, bad = {"checked": 1, "verified_first": 1}, {"checked": 2, "verified_first": 1}
        found = {"P1": 1, "P2": 2, "P3": 4}
        fake_run(self.r.main, "Q-1", lane="quick", evidence="verification", claims=ok, findings=found,
                 tokens=tokens(planning=100, review_1=200))
        fake_run(self.r.main, "Q-2", lane="quick", evidence="verification", claims=bad, owner={"fix": 1}, cap_stopped=True,
                 tokens=tokens(planning=300, review_1=400, fix_1=100, review_2=600), escapes=[
                     {"kind": "fix", "text": "x", "layer": "review"}])
        fake_run(self.r.main, "Q-3", lane="quick", evidence="run", claims={"checked": 0, "verified_first": 0},
                 tokens=tokens(planning=200, review_1=300))
        fake_run(self.r.main, "Q-4", lane="quick", evidence="verification", tokens={**counts(2400), "sessions": 1})
        fake_run(self.r.main, "F-1", lane="full", evidence="verification", claims=ok, tokens=tokens(building=5000, review_1=1000))
        fake_run(self.r.main, "F-2", lane="full", evidence="run", claims=ok, needs_you={"device": 2},
                 tokens=tokens(building=7000, review_1=3000))

    def board(self, *args) -> str:
        code, out = self.r.h("scoreboard", *args)
        self.assertEqual(code, 0, out)
        return out

    def test_each_kind_has_its_cost_beside_its_quality(self):
        self.six()
        found = json.loads(self.board("--json", "--totals"))["kinds"]
        quick, full = found["quick"], found["full"]
        self.assertEqual(list(found), ["quick", "full"])
        self.assertEqual((quick["runs"], quick["median"], quick["highest"]), (4, 950, 2400))  # of 300, 500, 1400, 2400
        self.assertEqual(quick["parts_unknown"], 1)
        self.assertEqual(quick["stretches"], {"planning": 200, "review_rounds": 300, "fix_rounds": 0})
        self.assertEqual((quick["review_rounds"], quick["per_review_round"]), (4, 350))  # of 200, 300, 400, 600
        self.assertEqual((quick["verified"], quick["per_verified_delivery"]), (3, 1533))  # 4,600 over 3
        self.assertEqual((full["verified"], full["per_verified_delivery"]), (1, 16000))
        self.assertEqual(quick["quality"], {"claims_checked": 3, "verified_first": 2, "claims_unknown": 1, "P1": 1, "P2": 2,
                                            "escapes": 1, "owner_touches": 1})
        self.assertEqual(full["quality"]["owner_touches"], 2)

    def test_the_board_prints_the_blocks(self):
        self.six()
        out = self.board()
        for said in ("quick · 4 runs · median 950 · highest 2,400", "parts unknown in 1 run",
                     "a verified delivery cost 1,533 tokens (4 runs, 3 verified)",
                     "a verified delivery cost 16,000 tokens (2 runs, 1 verified)",
                     "a Review round 350 (4 rounds)", "verified the first time 2 of 3 claims", "the last 14 days"):
            self.assertIn(said, out)

    def test_an_older_scorecard_reads_and_is_named(self):
        fake_run(self.r.main, "OLD-1", tokens={**counts(70), "sessions": 1})
        fake_run(self.r.main, "OLD-2")  # tokens unknown
        fake_run(self.r.main, "OLD-3", lane="deep", tokens={**counts(70), "sessions": 1})  # a Lane nobody knows today
        state = self.r.main / "task" / "_archive" / "OLD-2" / "state.yaml"
        state.write_text(state.read_text() + "kind: investigate\n")
        found = json.loads(self.board("--json", "--totals"))["kinds"]
        self.assertEqual((found["unknown"]["median"], found["unknown"]["parts_unknown"]), (70, 2))
        self.assertEqual((found["investigation"]["tokens_unknown"], found["investigation"]["median"]), (1, "unknown"))
        self.assertIn("investigation · 1 run · median unknown", self.board())

    def test_a_kind_with_nothing_verified_has_no_cost_of_a_delivery(self):
        fake_run(self.r.main, "Q-1", lane="quick", tokens=tokens(planning=9))
        self.assertIn("a verified delivery cost unknown: none of them was verified", self.board())

    def test_warned_and_stopped_runs_are_read_against_the_rest(self):
        self.six()
        found = json.loads(self.board("--json", "--totals"))["run_cap"]
        self.assertEqual([found[name]["runs"] for name in ("warned_or_stopped", "rest")], [1, 5])
        self.assertTrue(found["less_often"])  # 1 of 2, against 3 of 3
        self.assertIn("verified the first time less often", self.board())
        fake_run(self.r.main, "Q-2", lane="quick", cap_warned=True, claims={"checked": 1, "verified_first": 1})
        self.assertNotIn("less often", self.board())

    def test_json_alone_is_still_the_list_of_scorecards(self):
        self.six()
        self.assertEqual(len(json.loads(self.board("--json"))), 6)
        self.assertEqual(self.r.h("scoreboard", "--totals")[0], 2)

    def test_the_last_fourteen_days(self):
        today = dt.date(2026, 12, 20)

        def card(ticket, by_day, **more):
            return {"ticket": ticket, "tokens": {**counts(1), "by_day": {day: counts(n, cache_read=9) for day, n in by_day.items()}},
                    **more}
        spent = {**counts(50, input=7), "reviews": 1, "uncounted": 1}
        found = token_use.days([
            card("A", {"2026-12-18": 100, "2026-12-19": 200, "2026-12-20": 300}, verifier_reviews={"by_day": {"2026-12-20": spent}}),
            card("B", {"2026-12-06": 4000, "2026-12-07": 20, "2026-12-19": 5}),
            {"ticket": "OLD", "claimed": "2026-12-19T10:00:00+00:00", "tokens": counts(9)},
            {"ticket": "OLDER", "claimed": "2026-11-19T10:00:00+00:00", "tokens": counts(9)},
            {"ticket": "NONE", "claimed": "2026-12-19T10:00:00+00:00", "tokens": "unknown"}], today)
        self.assertEqual((len(found["days"]), found["days"][0]["day"], found["days"][-1]["day"]), (14, "2026-12-07", "2026-12-20"))
        self.assertEqual({row["day"]: (row["runs"], row["verifier_reviews"]) for row in found["days"] if row["runs"]},
                         {"2026-12-07": (20, 0), "2026-12-18": (100, 0), "2026-12-19": (205, 0), "2026-12-20": (300, 57)})
        self.assertEqual((found["median"], found["highest"], found["highest_day"]), (152, 357, "2026-12-20"))  # of 20 100 205 357
        self.assertEqual((found["runs_not_placed"], found["reviews_not_counted"]), (["OLD", "NONE"], 1))

    def test_no_day_with_tokens_has_no_median(self):
        found = token_use.days([], dt.date(2026, 12, 20))
        self.assertEqual((found["median"], found["highest"]), ("unknown", "unknown"))
        self.assertIn("no tokens are known", self.board())


if __name__ == "__main__":
    unittest.main()

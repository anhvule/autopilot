"""A review counts because the Verifier ran it: the run's own review files decide nothing (ADR 0007)."""
import datetime as dt
import json
import os
import sys
import unittest
from pathlib import Path

from support import CONFIG, HARNESS
from test_verifier import Claimed as Base

sys.path.insert(0, str(HARNESS.parent))
import verification  # noqa: E402
import verifier_reviews  # noqa: E402

BUG = 'def greet():\n    return "hi"\n\n\ndef total(a):\n    return a * 100\n'
P1 = {"severity": "P1", "file": "greet.py", "line": 2, "summary": "greet() is wrong"}


class Claimed(Base):
    def says(self, **kinds):
        self.plan.write_text(json.dumps(kinds))

    def calls(self):
        path = Path(f"{self.plan}.calls")
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def review_of(self, kind):
        return next(row for row in self.record()["reviews"] if row["kind"] == kind)

    def passes(self, *args):
        code, out = self.verify(*args)
        self.assertEqual(code, 0, out)
        return out

    def fails(self, words, *args):
        code, out = self.verify(*args)
        self.assertEqual(code, 1, out)
        self.assertIn(words, out)
        return out


class Dispatch(Claimed):
    def test_the_quick_lane_gets_fresh_eyes_on_the_pr_head(self):
        self.claim()
        base = self.r.sh("git", "rev-parse", "origin/main")
        self.assertIn("PASS fresh review", self.passes())
        [call] = self.calls()
        self.assertEqual((call["kind"], call["RANGE"]), ("fresh", f"{base}..{self.head()}"))
        self.assertTrue(call["ROOT"].endswith("_review-ABC-1"))
        self.assertFalse(Path(call["ROOT"]).exists())
        for hidden in ("RUN", "SCHEMA", "CHECKS", "EARLIER"):
            self.assertNotIn(hidden, call)
        row = self.review_of("fresh")
        self.assertEqual((row["result"], row["from"], row["covered"], row["findings"]), ("clean", base, self.head(), []))

    def test_a_reviewer_may_only_read_the_tree_and_write_in_its_own_folder(self):
        self.claim()
        self.passes()
        [call] = self.calls()
        args = call["args"]
        self.assertEqual(call["cwd"], str(Path(call["OUT"]).parent))
        self.assertTrue(Path(call["cwd"]).is_relative_to(self.home))
        self.assertEqual(args[args.index("--model") + 1], "claude-sonnet-5-5")
        self.assertEqual(args[args.index("--permission-mode") + 1], "dontAsk")
        self.assertEqual(args[args.index("--setting-sources") + 1], "user")
        allowed = args[args.index("--allowedTools") + 1:]
        self.assertIn(f"Edit(/{call['cwd']}/**)", allowed)
        self.assertIn(f"Bash(git -C {call['ROOT']} diff:*)", allowed)
        self.assertNotIn("Bash", allowed)
        self.assertNotIn("Read", allowed)

    def test_the_full_lane_gets_code_too_with_the_intent_the_contract_and_the_bases_checks(self):
        self.claim()
        self.r.force_state(lane="full")
        (self.r.main / ".harness" / "review-checks.md").write_text("### RC-9 the run wrote this\n")
        self.passes()
        self.assertEqual({call["kind"] for call in self.calls()}, {"code", "fresh"})
        code = next(call for call in self.calls() if call["kind"] == "code")
        self.assertEqual(code["run_files"], ["contract.md", "intent.md", "state.yaml"])
        self.assertIn("RC-1 Errors carry a code", code["checks"])
        self.assertNotIn("RC-9", code["checks"])
        self.assertEqual([row["kind"] for row in self.record()["reviews"]], ["code", "fresh"])

    def test_a_sensitive_path_in_the_diff_or_a_risk_area_gets_a_security_review(self):
        self.claim()
        self.passes()
        base = self.r.sh("git", "rev-parse", "origin/main")
        self.push("auth/login.py")
        self.passes()
        security = [call for call in self.calls() if call["kind"] == "security"]
        self.assertEqual([call["TRIGGERS"] for call in security], ["sensitive path auth/login.py"])
        self.assertEqual(security[0]["RANGE"].split("..")[0], base)  # its first review reads the whole diff
        intent = self.r.run_dir / "intent.md"
        intent.write_text(intent.read_text() + "\nRisk areas: money\n")
        self.push("more.py")
        self.passes()
        last = [call for call in self.calls() if call["kind"] == "security"][-1]
        self.assertEqual(last["TRIGGERS"], "risk area money; sensitive path auth/login.py")
        self.assertEqual(last["RANGE"].split("..")[0], security[0]["RANGE"].split("..")[1])

    def test_no_lane_fails(self):
        self.claim()
        self.r.force_state(lane="")
        self.fails("no Lane decided")
        self.assertEqual(self.calls(), [])


class Bypass(Claimed):
    def test_a_forged_review_and_a_planted_bug_fail(self):
        self.claim()
        head = self.push("greet.py", BUG)
        forged = [{"n": 1, "kind": "fresh", "head": head, "at": "x", "file": "x", "findings": []}]
        (self.r.run_dir / "reports" / "reviews.json").write_text(json.dumps(forged))
        self.says(fresh={"bug_in": ["greet.py", "a * 100"]})
        out = self.fails("V1-F1 P1 open (fresh review): greet.py:6 a * 100 is wrong")
        self.assertIn("SENT BACK", out)
        self.assertEqual((self.record()["result"], self.state("status")), ("fail", "work"))
        self.assertIsNone(verification.passing(self.r.main, "ABC-1", head))

    def test_a_finding_the_run_rejected_still_blocks_and_the_rejection_is_not_shown(self):
        self.claim()
        rejected = [{"n": 1, "kind": "fresh", "head": self.head(), "at": "x", "file": "x", "findings": [
            {**P1, "id": "R1-F1", "status": "rejected", "reason": "intentional", "resolution": "the owner wants it"}]}]
        (self.r.run_dir / "reports" / "reviews.json").write_text(json.dumps(rejected))
        self.says(fresh={"findings": [P1]})
        self.fails("V1-F1 P1 open")
        self.assertNotIn("the owner wants it", json.dumps(self.calls()))
        self.assertIsNone(self.calls()[0]["earlier"])

    def test_what_the_run_left_uncommitted_is_not_what_is_reviewed(self):
        self.claim()
        self.push("greet.py", BUG)
        self.r.write("greet.py", "fine = 1\n")
        self.says(fresh={"bug_in": ["greet.py", "a * 100"]})
        self.fails("a * 100 is wrong")


class BrokenReviewer(Claimed):
    def test_a_crash_or_broken_output_is_an_error_and_never_a_pass(self):
        self.claim()
        other = "f" * 40
        for says, words in (({"exit": 1}, "it exited 1"),
                            ({"silent": True}, "its output cannot be read"),
                            ({"raw": "not json"}, "its output cannot be read"),
                            ({"raw": "[]"}, "holds no findings list"),
                            ({"raw": "{}"}, "holds no findings list"),
                            ({"findings": "none"}, "findings must be a list"),
                            ({"findings": ["x"]}, "must be an object"),
                            ({"findings": [{**P1, "severity": "high"}]}, "severity must be one of"),
                            ({"findings": [{**P1, "summary": " "}]}, "has no summary"),
                            ({"kind": "code"}, "its output is a code review"),
                            ({"head": other}, "its `head` is ffffffffffff"),
                            ({"from": other}, "its `from` is ffffffffffff"),
                            ({"fixed": "V1-F1"}, "its `fixed` is not a list"),
                            ({"stdout": json.dumps({"is_error": True})}, "it ended with an error")):
            with self.subTest(words=words, says=says):
                self.says(fresh=says)
                out = self.fails("the fresh review failed: ")
                self.assertIn(words, out)
                self.assertIn("ERROR fresh review", out)
                self.assertEqual(self.record()["result"], "fail")
                # Not the run's fault: its claim stands, and no round is counted.
                self.assertEqual((self.state("status"), self.state("review_returns")), ("claimed-done", ""))
        self.says()
        self.passes()

    def test_a_program_that_is_not_there_is_an_error(self):
        self.claim()
        self.r.env["HARNESS_CLAUDE"] = "/nowhere/claude"
        self.fails("the fresh review failed: it could not start")

    def test_an_error_keeps_the_open_findings_and_the_other_reviewers_work(self):
        self.claim()
        self.r.force_state(lane="full")
        self.says(fresh={"findings": [P1]}, code={"exit": 3})
        out = self.fails("the code review failed: it exited 3")
        self.assertIn("V2-F1 P1 open (fresh review)", out)
        self.says(fresh={"exit": 1})
        self.push("next.py")
        self.reclaim()
        self.fails("V2-F1 P1 open (fresh review)")
        self.says()
        self.reclaim()
        self.fails("V2-F1 P1 open (fresh review)")  # a clean output does not close what it does not name


class Rounds(Claimed):
    def test_a_later_head_is_read_from_the_last_one_and_the_open_finding_is_checked(self):
        self.claim()
        first = self.head()
        self.says(fresh={"findings": [P1]})
        self.fails("V1-F1 P1 open")
        second = self.push("greet.py", 'def greet():\n    return "hi!"\n')
        self.says(fresh={"fixed": ["V1-F1"]})
        self.reclaim()
        self.passes()
        call = self.calls()[-1]
        self.assertEqual(call["RANGE"], f"{first}..{second}")
        self.assertEqual([f["id"] for f in call["earlier"]["open"]], ["V1-F1"])
        self.assertEqual(self.review_of("fresh")["fixed"], ["V1-F1"])
        self.assertEqual(self.state("status"), "delivered")
        self.assertFalse((self.r.run_dir / "reports" / "verification.json").exists())

    def test_the_same_head_is_not_reviewed_twice(self):
        self.claim()
        self.passes()
        self.assertIn("already reviewed", self.passes())
        self.assertEqual(len(self.calls()), 1)

    def test_after_a_rebase_the_whole_diff_is_read_and_open_findings_stay(self):
        self.claim()
        self.says(fresh={"findings": [P1]})
        self.fails("V1-F1")
        self.r.sh("git", "-C", str(self.r.root), "commit", "-q", "--amend", "-m", "reworded")
        self.r.sh("git", "-C", str(self.r.root), "push", "-q", "-f", "origin", "HEAD")
        self.says()
        self.reclaim()
        self.fails("V1-F1 P1 open")
        base = self.r.sh("git", "rev-parse", "origin/main")
        self.assertEqual(self.calls()[-1]["RANGE"], f"{base}..{self.head()}")

    def test_a_failure_goes_back_to_the_run_and_counts_as_a_round(self):
        self.claim()
        self.says(fresh={"findings": [{**P1, "summary": "two\nlines: x"}]})
        self.fails("SENT BACK")
        self.assertEqual((self.state("status"), self.state("review_returns"), self.state("waiting")), ("work", "1", ""))
        self.assertEqual(self.state("claimed"), "")
        report = json.loads((self.r.run_dir / "reports" / "verification.json").read_text())
        self.assertEqual([f["id"] for f in report["findings"]], ["V1-F1"])
        self.assertTrue(json.loads(self.r.h("state", "ABC-1", "--json")[1])["returned"])
        self.assertIn("ROUND 2", self.r.h("review", "ABC-1", "status")[1])
        self.assertEqual(self.card()["review_rounds"], 2)
        # The run's own `done` still passes on the same tree: only its new claim is checked again.
        self.assertEqual(self.r.h("done", "ABC-1")[0], 0)
        self.held_elsewhere()
        self.assertNotIn("returned", json.loads(self.r.h("state", "ABC-1", "--json")[1]))
        out = self.fails("already reviewed")  # round 1 of its own and two failed claims: round 3
        self.assertIn("WAITING-OWNER ABC-1 Review round 3 ended with a failed Verification", out)
        self.assertEqual((self.state("status"), self.state("waiting"), self.state("review_cap_round")), ("work", "owner", "3"))
        self.assertIn("round cap (round 3) is open", self.r.h("done", "ABC-1")[1])

    def capped(self):
        self.claim()
        self.r.force_state(review_returns="1")
        self.says(fresh={"findings": [P1]})
        self.fails("WAITING-OWNER")
        self.held_elsewhere()

    def test_another_round_allows_one_more_claim_and_a_second_failure_asks_again(self):
        self.capped()
        self.assertEqual(self.r.owner("another-round", "go on")[0], 0)
        self.assertEqual((self.state("waiting"), self.state("review_returns")), ("", "2"))
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.held_elsewhere()
        self.fails("Review round 4 ended with a failed Verification")

    def test_an_owner_fix_starts_the_count_over(self):
        self.capped()
        self.assertEqual(self.r.owner("fix", "x", "--layer", "review")[0], 0)
        self.assertEqual((self.state("waiting"), self.state("review_returns"), self.state("review_returned")), ("", "", ""))
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("has not claimed done", out)

    def test_a_failed_check_goes_back_too(self):
        self.claim()
        self.push("broken")
        self.fails("test failed on the PR head")
        self.assertEqual((self.state("status"), self.state("review_returns")), ("work", "1"))

    def test_a_pr_that_is_not_the_tickets_is_the_owners_and_is_not_reviewed(self):
        self.claim()
        self.gh(base="other")
        self.fails("the PR targets other")
        self.assertEqual((self.state("status"), self.calls()), ("claimed-done", []))

    def test_what_does_not_block_is_listed(self):
        self.claim()
        self.push("greet.py", BUG)
        self.says(fresh={"findings": [{**P1, "severity": "P3"},
                                      {**P1, "file": "tickets/ABC-1.md", "line": 1, "origin": "pre-existing"}]})
        out = self.passes()
        self.assertIn("V1-F1 P3 new, does not block", out)
        self.assertIn("V1-F2 P1 pre-existing, does not block", out)

    def test_a_softened_severity_or_origin_blocks(self):
        self.claim()
        self.push("greet.py", BUG)
        self.says(fresh={"findings": [{**P1, "line": 6, "origin": "pre-existing"},  # the run wrote that line
                                      {**P1, "severity": "P3", "tags": ["data-integrity"]},
                                      {**P1, "severity": "P3", "check": "RC-1"}]})
        self.fails("V1-F1 P1 open")
        found = self.review_of("fresh")["findings"]
        self.assertEqual([(f["severity"], f["origin"]) for f in found[:2]], [("P1", "new"), ("P2", "new")])


class OwnerAnswer(Claimed):
    def setUp(self):
        super().setUp()
        self.claim()
        self.says(fresh={"findings": [P1]})
        self.fails("V1-F1")

    def test_a_dismissed_finding_no_longer_blocks_this_head(self):
        self.assertEqual(self.r.token("dismiss", "V1-F1", "--note", "greet is right")[0], 0)
        out = self.passes("--dismiss", "V1-F1")
        self.assertIn("DISMISSED V1-F1", out)
        self.assertEqual((self.state("status"), len(self.calls())), ("delivered", 1))
        [found] = self.review_of("fresh")["findings"]
        self.assertEqual((found["status"], found["resolution"]), ("dismissed", "greet is right"))
        self.assertTrue(self.state("claimed"))

    def test_it_stays_dismissed_on_a_later_head_and_the_reviewer_is_told(self):
        self.push("next.py")
        self.assertEqual(self.r.token("dismiss", "V1-F1", "--note", "no")[0], 0)
        out = self.passes("--dismiss", "V1-F1")
        self.assertIn("next claim is checked with this answer", out)
        self.assertEqual((self.state("status"), len(self.calls())), ("work", 1))
        self.says()
        self.reclaim()
        self.passes()
        self.assertEqual([f["id"] for f in self.calls()[-1]["earlier"]["dismissed"]], ["V1-F1"])

    def test_it_needs_a_reason_an_open_finding_and_the_owner(self):
        self.assertEqual(self.r.token("dismiss", "V1-F1")[0], 2)
        self.assertEqual(self.verify("--note", "x")[0], 2)
        self.assertIn("no open finding V9-F9", self.r.token("dismiss", "V9-F9", "--note", "x")[1])
        # Outside an agent session is not enough: a run that hides where it is still has no token.
        for note in ((), ("--note", "x")):
            code, out = self.verify("--dismiss", "V1-F1", *note)
            self.assertEqual(code, 1, out)
            self.assertIn("needs an Owner token", out)
        self.assertEqual(self.review_of("fresh")["findings"][0]["status"], "open")
        self.assertEqual(self.r.token("dismiss", "V1-F1", "--note", "x")[0], 0)
        self.r.env["CLAUDECODE"] = "1"
        code, out = self.verify("--dismiss", "V1-F1", "--note", "x")
        self.assertEqual(code, 1, out)
        self.assertIn("the run cannot verify itself", out)
        self.assertEqual(self.review_of("fresh")["findings"][0]["status"], "open")

    def test_a_claim_sent_back_can_be_checked_again_by_hand_without_a_new_round(self):
        self.fails("V1-F1 P1 open")
        self.assertEqual((self.state("status"), self.state("review_returns")), ("work", "1"))
        self.push("next.py")
        self.fails("has not claimed done again")


class EndsItsWait(Claimed):
    """A Verification that passes ends the owner wait it answers, and no other (live-trial-1-fixes 04)."""
    WRONG = "V1-F1 is wrong: greet() is right"

    def setUp(self):
        super().setUp()
        self.claim()

    def sent_back(self, *findings):
        self.says(fresh={"findings": list(findings or [P1])})
        self.fails("SENT BACK")

    def waits(self, reason):
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", reason)[0], 3)

    def dismiss(self, finding="V1-F1"):
        self.assertEqual(self.r.token("dismiss", finding, "--note", "it is right")[0], 0)
        return self.verify("--dismiss", finding)

    def waiting(self):
        return self.state("waiting"), self.state("waiting_reason")

    def shown(self):
        found = json.loads(self.r.h("state", "ABC-1", "--json")[1])
        return found["status"], found["done"], found["waiting"], found["waiting_reason"]

    def journal(self):
        return (self.r.run_dir / "journal.md").read_text()

    def test_a_dismissal_and_the_pass_that_follows_leave_no_wait(self):
        self.sent_back()
        self.waits(self.WRONG)
        code, out = self.dismiss()
        self.assertEqual(code, 0, out)
        self.assertEqual((self.shown(), self.state("waiting_since")), (("delivered", True, "", ""), ""))
        self.assertIn(f"ended the wait on the owner: {self.WRONG}", self.journal())
        self.assertIn("WAIT ENDED ABC-1", out)

    def test_the_dismissal_ends_it_also_when_something_else_still_fails(self):
        """The second verify of the trial: the finding was answered, and the PR failed for another reason."""
        self.sent_back()
        self.waits(self.WRONG)
        self.gh(base="other")
        code, out = self.dismiss()
        self.assertEqual(code, 1, out)
        self.assertEqual((self.state("status"), self.waiting()), ("work", ("", "")))
        self.assertIn("the owner's dismissal of V1-F1 ended the wait", self.journal())

    def test_the_dismissal_ends_it_also_when_the_check_cannot_run(self):
        self.sent_back()
        self.waits(self.WRONG)
        self.r.gh_state.unlink()
        self.assertNotEqual(self.dismiss()[0], 0)
        self.assertEqual(self.waiting(), ("", ""))

    def test_a_wait_about_two_findings_ends_with_the_second_answer(self):
        self.sent_back(P1, {**P1, "line": 1, "summary": "greet() has no docstring"})
        self.waits("V1-F1 and V1-F2 are wrong: greet() is right")
        self.assertEqual(self.dismiss()[0], 1)
        self.assertEqual(self.waiting()[0], "owner")
        code, out = self.dismiss("V1-F2")
        self.assertEqual((code, self.waiting()), (0, ("", "")), out)

    def test_a_dismissal_leaves_a_wait_about_another_finding(self):
        self.sent_back(P1, {**P1, "line": 1, "summary": "greet() has no docstring"})
        self.waits("V1-F2 is wrong: it needs none")
        self.assertEqual(self.dismiss()[0], 1)
        self.assertEqual(self.waiting(), ("owner", "V1-F2 is wrong: it needs none"))

    def test_a_pass_with_no_dismissal_ends_what_the_verifier_was_asked_about(self):
        for reason in ("The Verifier refuses the PR's base: is it right?", "Verifier: approve the contract",
                       "base conflict in README.md"):
            with self.subTest(reason):
                self.gh(base="other")
                self.r.force_state(status="work", review_returned=self.head(), waiting="", waiting_reason="")
                self.waits(reason)
                self.fails("the PR targets other")
                self.assertEqual(self.waiting(), ("owner", reason))  # a failure answers nothing
                self.gh(base="main")
                self.passes()
                self.assertEqual(self.shown(), ("delivered", True, "", ""))

    def test_a_wait_about_something_else_survives_the_pass(self):
        self.sent_back()
        for reason in ("may I drop the table?", "run cap: hours", "may I drop the table V1-F1 names?",
                       "forward-port conflict in greet.py"):
            with self.subTest(reason):
                self.r.force_state(status="work", review_returned=self.head(), waiting="", waiting_reason="")
                self.waits(reason)
                if verification.load(self.r.main, "ABC-1", self.head())["result"] == "fail":
                    self.assertEqual(self.dismiss()[0], 0)
                else:
                    self.passes()
                self.assertEqual(self.shown(), ("delivered", True, "owner", reason))

    def test_a_retry_cap_is_asked_again_when_the_wait_over_it_ends(self):
        self.sent_back()
        self.waits(self.WRONG)
        self.r.force_state(waiting_cap="TEST_FAIL")
        self.assertEqual(self.dismiss()[0], 0)
        self.assertEqual(self.waiting(), ("owner", "Retry cap: TEST_FAIL"))

    def test_a_run_that_never_waited_is_as_before(self):
        self.passes()
        self.assertEqual(self.shown(), ("delivered", True, "", ""))
        self.assertNotIn("ended the wait", self.journal())

    def test_a_run_delivered_before_this_shows_no_such_wait(self):
        """A state an older version left: delivered, with the wait still in it."""
        self.passes()
        self.r.force_state(waiting="owner", waiting_reason=self.WRONG)
        self.assertEqual(self.shown(), ("delivered", True, "", ""))
        self.r.force_state(waiting_reason="may I drop the table?")
        self.assertEqual(self.shown(), ("delivered", True, "owner", "may I drop the table?"))
        self.r.force_state(status="claimed-done", waiting_reason=self.WRONG)
        self.assertEqual(self.shown(), ("claimed-done", True, "owner", self.WRONG))


class Cost(Claimed):
    def test_every_review_is_on_the_scorecard_and_an_unknown_cost_is_not_zero(self):
        self.claim()
        self.assertEqual(self.card()["verifier_reviews"]["reviews"], 0)
        self.passes()
        used = {"input": 10, "output": 20, "cache_read": 30, "cache_write": 40}
        self.assertEqual(self.card()["verifier_reviews"], {
            "reviews": 1, "usd": 0.25, "unpriced": 0, "tokens": used,
            "by_day": {dt.date.today().isoformat(): {**used, "reviews": 1, "uncounted": 0}}})
        self.passes()  # reviewed before: nothing more to pay, and the first bill is kept
        self.assertEqual(self.card()["verifier_reviews"]["usd"], 0.25)
        self.push("next.py")
        self.says(fresh={"stdout": "done", "exit": 1})
        self.fails("it exited 1")
        card = self.card()["verifier_reviews"]
        self.assertEqual((card["reviews"], card["usd"], card["unpriced"]), (2, 0.25, 1))
        self.assertIn("Verifier reviews 2 · $0.25 (1 with no known cost)", self.r.h("scoreboard")[1])

    def test_a_result_with_no_numbers_is_unknown(self):
        for text in ("", "[]", "{}", '{"total_cost_usd": null}', '{"total_cost_usd": true}'):
            self.assertEqual(verifier_reviews.spent(text), {"usd": "unknown", "tokens": "unknown"}, text)


if __name__ == "__main__":
    unittest.main()

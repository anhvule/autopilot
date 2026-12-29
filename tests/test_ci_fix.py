"""pr lifecycle 09: `harness ci-fix` gives a delivered PR's red CI or conflict back to the run, with no owner in it."""
import contextlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from support import HARNESS, PLUGIN, remembered
from test_gate_guard import GuardCase
from test_harness import LifecycleBase
from test_hotfix import Release
from test_learn import fake_run
from test_owner_fix import Fixes
from test_review_rounds import P2
from test_stale_base import move_base
from test_verifier import CHECK

sys.path.insert(0, str(PLUGIN / "autopilot"))
import autopilot  # noqa: E402
import pr_health  # noqa: E402

OUTAGE = "Error: getaddrinfo ENOTFOUND registry.npmjs.org"
LOG = f"unit\tinstall\t2026-12-29T01:02:03.4567890Z {OUTAGE}\nunit\tinstall\t2026-12-29T01:02:04.0000000Z exit code 1"


def job(name, run=77, conclusion="FAILURE"):
    """A check of GitHub Actions, as `gh pr view --json statusCheckRollup` gives it."""
    return {"__typename": "CheckRun", "name": name, "status": "COMPLETED", "conclusion": conclusion,
            "detailsUrl": f"https://github.com/acme/repo/actions/runs/{run}/job/9{run}"}


class CiFix(Fixes):
    """A run whose `done` exited 0. `deliver_it` has the Verifier pass it too."""

    @remembered
    def deliver_it(self):
        proc = self.other_process()  # as `judged`, but it ends here
        try:
            code, out = self.verify()
        finally:
            proc.kill()
            proc.wait()
        self.mine()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state("status"), "delivered")

    def red(self, *names, **more):
        self.gh(statusCheckRollup=[job(name) for name in names or ("unit",)], **more)

    def conflicted(self):
        self.gh(mergeable="CONFLICTING", statusCheckRollup=[])

    def green(self):
        self.gh(mergeable="MERGEABLE", statusCheckRollup=[job("unit", conclusion="SUCCESS")])

    def ci_fix(self, *args):
        return self.r.h("ci-fix", "ABC-1", *args)

    def fixed(self):
        code, out = self.ci_fix()
        self.assertEqual(code, 0, out)
        return out

    def rerun(self, *lines):
        return self.ci_fix("--rerun", *(part for line in lines or (OUTAGE,) for part in ("--log-line", line)))

    def events(self):
        path = self.r.run_dir / "owner-events.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        return [row for row in rows if row["kind"] == "ci-fix"]

    def reruns(self):
        return json.loads(self.r.gh_state.read_text()).get("reruns", [])

    def refused(self, *says, args=(), code=2, status=None):
        """Nothing is recorded, reopened or restarted."""
        before = self.state("status"), self.events(), self.reruns()
        got, out = self.ci_fix(*args)
        self.assertEqual(got, code, out)
        for text in says:
            self.assertIn(text, out)
        self.assertEqual((self.state("status"), self.events(), self.reruns()), before)
        return out


class Reopens(CiFix):
    def test_red_ci_reopens_a_delivered_run_and_the_usual_route_delivers_it_again(self):
        self.deliver_it()
        self.red("unit", "lint")
        out = self.fixed()
        self.assertIn("CI red: lint, unit", out)
        [event] = self.events()
        self.assertEqual((event["problem"], event["failing"], event["head"]), ("red", ["lint", "unit"], self.first))
        self.assertEqual(self.state("status"), "work")
        self.assertIn("CI red: lint, unit", (self.r.run_dir / "journal.md").read_text())
        self.assertEqual(self.r.guard("Edit", {"file_path": str(self.r.main / "README.md")})[0], 2)  # an active run again
        self.assertEqual(self.fixes(), [])  # nothing is pinned

        self.change("hello")
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        for redo in ("checks on final tree", "every item proven", "review covers HEAD, no open P1/P2"):
            self.assertIn(f"FAIL {redo}", out)
        code, out = self.redeliver()
        self.assertEqual(code, 0, out)
        self.assertNotIn("owner fix", out)  # and no Reproduction is asked for
        self.assertEqual(self.state("status"), "claimed-done")
        self.green()
        self.deliver_it()
        self.assertEqual(self.card()["grade"], "A")

    def test_a_claim_the_verifier_has_not_checked_yet_is_reopened_too(self):
        self.red()
        self.fixed()
        self.assertEqual(self.state("status"), "work")

    def test_a_reopened_run_has_no_claim_and_no_delivery_until_it_is_done_again(self):
        self.deliver_it()
        self.assertTrue(self.state("claimed") and self.state("delivered"))
        self.red()
        self.fixed()
        self.assertEqual((self.state("claimed"), self.state("delivered")), ("", ""))
        self.assertEqual(self.r.h("done", "ABC-1")[0], 0)
        self.assertTrue(self.state("claimed") and self.state("delivered"))

    def test_the_same_problem_on_the_same_head_is_one_event(self):
        self.deliver_it()
        self.red()
        self.fixed()
        self.assertIn("already", self.fixed())
        self.change("hello")  # committed and not pushed: the PR head is still the one that is recorded
        self.fixed()
        self.assertEqual(len(self.events()), 1)

    def test_another_problem_on_the_same_head_is_another_event(self):
        self.red()
        self.fixed()
        self.red("unit", "e2e")
        self.fixed()
        self.conflicted()
        self.fixed()
        self.assertEqual([event["text"] for event in self.events()],
                         ["CI red: unit", "CI red: e2e, unit", "conflicts with main"])

    def test_the_same_check_red_on_the_next_head_is_another_event(self):
        self.red()
        self.fixed()
        self.change("hello")
        self.assertEqual(self.redeliver()[0], 0)
        self.fixed()
        self.assertEqual([event["head"] for event in self.events()], [self.first, self.head()])

    def test_a_conflict_goes_through_sync_to_a_new_done(self):
        self.deliver_it()
        move_base(self.r, "README.md", "theirs\n")  # the run changed the same line
        self.conflicted()
        self.assertIn("harness sync ABC-1", self.fixed())
        self.assertEqual((self.events()[0]["problem"], self.events()[0]["failing"]), ("conflicted", []))
        code, out = self.r.h("sync", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("CONFLICT ABC-1 in files this run changed: README.md", out)
        self.r.write("README.md", "theirs\nSee greet.\n")
        self.r.sh("git", "-C", str(self.r.root), "add", "README.md")
        self.r.sh("git", "-C", str(self.r.root), "commit", "-q", "--no-edit")
        code, out = self.redeliver()
        self.assertEqual(code, 0, out)
        self.green()
        self.deliver_it()

    def test_a_conflict_in_another_file_waits_on_the_owner_as_sync_does(self):
        self.r.sh("git", "mv", "README.md", "GUIDE.md")
        move_base(self.r, "GUIDE.md", "demo\nx\n")  # the same line, under a name the run did not touch
        self.conflicted()
        self.fixed()
        code, out = self.r.h("sync", "ABC-1")
        self.assertEqual(code, 3, out)
        self.assertEqual(self.state("waiting"), "owner")


class Refusals(CiFix):
    def test_a_green_or_pending_pr_has_nothing_to_fix(self):
        self.green()
        self.refused("nothing to fix", "green", code=1)
        self.gh(statusCheckRollup=[job("unit", conclusion="")])
        self.refused("nothing to fix", "pending", code=1)
        self.refused("nothing to fix", args=("--rerun", "--log-line", OUTAGE), code=1)

    def test_a_pr_that_is_not_open(self):
        for state in ("MERGED", "CLOSED"):
            self.red(state=state)
            self.refused(state.lower())

    def test_a_head_that_is_not_the_runs_own(self):
        self.red(headRefOid="f" * 40)
        self.refused("ffffffffffff", self.first[:12], "not this run's")

    def test_commits_that_are_not_on_the_pr_yet(self):
        self.red()
        self.change("hello")
        self.refused("not this run's")

    def test_github_that_cannot_be_read(self):
        self.red()
        self.r.env["HARNESS_GH"] = "false"
        got, out = self.ci_fix()
        self.assertEqual(got, 2, out)
        self.assertIn("cannot read", out)
        self.assertEqual((self.state("status"), self.events()), ("claimed-done", []))

    def test_a_run_that_waits(self):
        self.red()
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", "pick a colour")[0], 3)
        self.refused("waiting on the owner: pick a colour")

    def test_a_run_that_was_cleaned(self):
        self.red(state="MERGED")
        self.assertEqual(self.r.h("cleanup", "ABC-1")[0], 0)
        code, out = self.ci_fix()
        self.assertEqual(code, 2, out)
        self.assertIn("cleaned", out)

    def test_a_claim_the_verifier_sent_back_is_already_the_runs(self):
        self.red()
        self.r.force_state(status="work", review_returned=self.first)
        self.refused("has not claimed done")

    def test_rerun_and_its_line_go_together(self):
        self.red(logs={"77": LOG})
        self.refused("--log-line", args=("--rerun",))
        self.refused("--rerun", args=("--log-line", OUTAGE))

    def test_the_owner_verbs_know_no_ci_fix(self):
        self.assertEqual(self.r.h("owner", "ABC-1", "ci-fix", "CI was red")[0], 2)
        self.assertEqual(self.events(), [])


class BeforeDelivery(LifecycleBase):
    def test_a_run_with_no_pr_or_no_claim_is_refused(self):
        head = self.start()
        code, out = self.r.h("ci-fix", "ABC-1")
        self.assertEqual(code, 2, out)
        self.assertIn("no PR", out)
        self.deliver(head)
        self.r.gh_state.write_text(json.dumps({**json.loads(self.r.gh_state.read_text()), "statusCheckRollup": [job("unit")]}))
        code, out = self.r.h("ci-fix", "ABC-1")
        self.assertEqual(code, 2, out)
        self.assertIn("has not claimed done", out)
        self.assertFalse((self.r.run_dir / "owner-events.jsonl").exists())


class HotfixPr(Release):
    """`sync` refuses a Hotfix, so its conflict is the owner's. Its red CI is the run's, as on any PR."""

    def setUp(self):
        super().setUp()
        self.release_branch()
        self.to_gate()
        self.assertEqual(self.go()[0], 0)
        self.commit_fix()
        self.assertEqual(self.pr()[0], 0)
        self.r.force_state(status="claimed-done")

    def health(self, **values):
        self.r.gh_state.write_text(json.dumps({**self.gh(), **values}))

    def test_a_conflict_is_the_owners(self):
        self.health(mergeable="CONFLICTING")
        code, out = self.r.h("ci-fix", "ABC-1")
        self.assertEqual(code, 2, out)
        self.assertIn("Hotfix", out)
        self.assertIn("harness wait ABC-1 owner", out)
        self.assertEqual(self.state("status"), "claimed-done")

    def test_red_ci_is_the_runs(self):
        self.health(statusCheckRollup=[job("unit")])
        code, out = self.r.h("ci-fix", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state("status"), "work")


class Rounds(CiFix):
    """The delta of a CI fix is reviewed after a delivery that used up the rounds, and only a delivery starts them over."""

    def round(self, n, findings=()):
        start = self.covered
        self.covered = self.change(f"hi{n}")
        self.n += 1
        return self.r.h("review", "ABC-1", "record", "--file",
                        self.r.review("fresh", self.covered, findings, n=self.n, start=start))

    def third_round(self):
        """Delivered or claimed with three rounds behind it."""
        self.r.force_state(status="work")
        self.assertEqual(self.round(2)[0], 0)
        self.assertEqual(self.round(3)[0], 0)
        self.assertEqual(self.redeliver()[0], 0)
        self.assertEqual(self.card()["review_rounds"], 3)

    def test_after_a_delivery_the_delta_gets_its_rounds_as_after_an_owner_fix(self):
        self.third_round()
        self.deliver_it()
        self.red()
        self.fixed()
        code, out = self.round(4, [P2])
        self.assertEqual(code, 0, out)
        self.assertNotIn("WAITING-OWNER", out)
        self.assertEqual(self.r.h("review", "ABC-1", "resolve", f"R{self.n}-F1", "--how", "fixed")[0], 0)
        self.assertEqual(self.round(5)[0], 0)
        code, out = self.redeliver()
        self.assertEqual(code, 0, out)

    def test_a_claim_alone_does_not_start_the_rounds_over(self):
        self.third_round()
        self.red()
        self.fixed()
        code, out = self.round(4, [P2])
        self.assertEqual(code, 3, out)
        self.assertIn("Review round 4", out)

    def test_a_claim_keeps_the_verifiers_returns(self):
        self.r.force_state(review_returns="2", review_returned=self.first, review_returned_at="2026-12-29T00:00:00+00:00")
        self.red()
        self.fixed()
        self.assertEqual(self.state("review_returns"), "2")
        self.assertNotIn("returned", json.loads(self.r.h("state", "ABC-1", "--json")[1]))  # it was not sent back now

    def test_a_status_the_run_wrote_itself_is_no_delivery(self):
        self.third_round()
        self.r.force_state(status="delivered", delivered="2026-12-29T00:00:00+00:00")
        self.red()
        self.fixed()
        self.assertEqual(self.round(4, [P2])[0], 3)

    def test_one_head_starts_them_over_once(self):
        self.deliver_it()
        self.red()
        self.fixed()
        self.assertEqual(self.state("review_reset_n"), "1")
        self.r.force_state(review_reset_n="0", status="delivered")
        self.fixed()
        self.assertEqual((self.state("status"), self.state("review_reset_n")), ("work", "0"))


class Counted(CiFix):
    def test_the_grade_is_a_with_none_one_and_three(self):
        self.assertEqual((self.card()["grade"], self.card()["ci_fix"]), ("A", {"fixes": 0, "reruns": 0, "events": []}))
        for n, names in enumerate((("a",), ("b",), ("c",)), 1):
            self.red(*names)
            self.assertIn("grade now A", self.fixed())
            card = self.card()
            self.assertEqual((card["grade"], card["ci_fix"]["fixes"]), ("A", n))
            self.assertEqual((card["escapes"], sum(card["owner"].values())), ([], 0))

    def test_it_does_not_hide_what_the_owner_reported(self):
        self.report()
        self.r.force_state(status="claimed-done")
        self.red()
        self.assertIn("grade now C", self.fixed())

    def test_the_scoreboard_and_retros_input_have_the_events(self):
        fake_run(self.r.main, "OLD-1", version=self.card()["version"])  # a Scorecard from before the count
        self.red(logs={"77": LOG})
        self.assertEqual(self.rerun()[0], 0)
        self.fixed()
        self.assertNotIn("CI-FIX", self.r.h("scoreboard", "--since-retro")[1])  # it works again, so it is not finished
        self.assertEqual(self.r.h("done", "ABC-1")[0], 0)
        code, out = self.r.h("scoreboard", "--since-retro")
        self.assertEqual(code, 0, out)
        self.assertIn("CI fixes 1 · restarts 1", out)
        self.assertIn(f"CI-FIX ABC-1 CI red: unit at {self.first[:12]}", out)
        self.assertIn(f"CI-RESTART ABC-1 CI red: unit at {self.first[:12]}", out)
        self.assertIn(OUTAGE, out)
        cards = {card["ticket"]: card for card in json.loads(self.r.h("scoreboard", "--since-retro", "--json")[1])}
        self.assertEqual([event["head"] for event in cards["ABC-1"]["ci_fix"]["events"]], [self.first] * 2)
        self.assertNotIn("ci_fix", cards["OLD-1"])


class OnlyOldScorecards(LifecycleBase):
    def test_a_board_without_the_count_still_reads(self):
        fake_run(self.r.main, "OLD-1")
        code, out = self.r.h("scoreboard")
        self.assertEqual(code, 0, out)
        self.assertNotIn("CI fixes", out)


class Outage(CiFix):
    def setUp(self):
        super().setUp()
        self.red(logs={"77": LOG})

    def test_ci_is_restarted_and_the_run_stays_delivered(self):
        self.deliver_it()
        code, out = self.rerun()
        self.assertEqual(code, 0, out)
        self.assertEqual((self.reruns(), self.state("status")), (["77"], "delivered"))
        [event] = self.events()
        self.assertEqual((event["rerun"], event["log"], event["head"], event["failing"]),
                         (["77"], [OUTAGE], self.first, ["unit"]))
        for name in ("journal.md", "handoff.md"):  # where the owner can judge the words
            self.assertIn(OUTAGE, (self.r.run_dir / name).read_text(), name)
        self.assertEqual(self.r.h("handoff-check", "ABC-1")[0], 0)
        card = self.card()
        self.assertEqual((card["grade"], card["ci_fix"]["fixes"], card["ci_fix"]["reruns"]), ("A", 0, 1))
        self.assertEqual(card["evidence"], "verification")
        self.assertEqual(self.r.h("done", "ABC-1")[0], 0)
        self.assertEqual(self.state("status"), "delivered")

    def test_text_the_log_does_not_have_is_refused(self):
        self.refused("run 77", args=("--rerun", "--log-line", "the runner lost its network"), code=1)
        self.refused("run 77", args=("--rerun", "--log-line", OUTAGE, "--log-line", "made up by the run"), code=1)
        for blank in ("", "  ", "two\nlines"):
            self.refused("--log-line", args=("--rerun", "--log-line", blank))

    def test_a_line_has_to_say_something(self):
        for short in ("e", "Error", "exit code 1", "x" * 14, f"  {'x' * 14}   "):
            self.refused("15 characters", args=("--rerun", "--log-line", short))

    def test_a_part_of_a_line_is_not_a_line(self):
        """Out of its line a text can say an outage where the line says a failed test."""
        self.gh(logs={"77": "unit\ttest\t2026-12-29T01:02:03.4567890Z FAIL retries after 502 Bad Gateway: 1 != 2\n"
                            "unit\ttest\t2026-12-29T01:02:03.5567890Z FAIL gives up after 502 Bad Gateway: 3 != 4"})
        for part in ("502 Bad Gateway", "FAIL retries after 502 Bad Gateway"):
            self.refused("whole line", args=("--rerun", "--log-line", part), code=1)

    def test_a_line_is_found_without_its_time_colours_and_the_space_around_it(self):
        self.gh(logs={"77": f"unit\tinstall\t\ufeff2026-12-29T01:02:03.4567890Z \x1b[31m  {OUTAGE}\x1b[0m \r\n"})
        code, out = self.rerun(f"  {OUTAGE} ")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.events()[0]["log"], [OUTAGE])

    def test_a_log_that_cannot_be_read_is_refused(self):
        self.gh(logs={})
        self.refused("cannot read the failed log of run 77", args=("--rerun", "--log-line", OUTAGE))

    def test_every_failed_run_needs_its_own_reason_and_is_restarted_once(self):
        checks = [job("unit"), job("unit 2"), job("e2e", 78), job("docs", 79, "SUCCESS")]
        self.gh(statusCheckRollup=checks, logs={"77": LOG, "78": "e2e\trun\tAssertionError: 1 != 2\ne2e\trun\t502 Bad Gateway"})
        self.refused("run 78", args=("--rerun", "--log-line", OUTAGE), code=1)
        code, out = self.rerun(OUTAGE, "502 Bad Gateway")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.reruns(), ["77", "78"])

    def test_the_second_time_on_one_head_waits_on_the_owner(self):
        self.assertEqual(self.rerun()[0], 0)
        code, out = self.rerun()
        self.assertEqual(code, 3, out)
        self.assertIn("WAITING-OWNER ABC-1", out)
        self.assertEqual((self.reruns(), len(self.events())), (["77"], 1))
        self.assertEqual(self.state("waiting"), "owner")
        self.assertIn("CI red: unit", self.state("waiting_reason"))
        self.refused("waiting on the owner")  # and the run cannot go round its own wait

    def test_a_fix_is_still_open_after_a_restart_that_did_not_help(self):
        self.assertEqual(self.rerun()[0], 0)
        self.fixed()
        self.assertEqual((self.state("status"), len(self.events())), ("work", 2))

    def test_the_next_head_has_a_restart_of_its_own(self):
        self.assertEqual(self.rerun()[0], 0)
        self.fixed()
        self.change("hello")
        self.assertEqual(self.redeliver()[0], 0)
        self.assertEqual(self.rerun()[0], 0)
        self.assertEqual(self.reruns(), ["77", "77"])

    def test_a_run_that_reopened_first_may_restart_until_it_commits(self):
        self.deliver_it()
        self.fixed()
        code, out = self.rerun()
        self.assertEqual(code, 0, out)
        self.assertIn("harness done ABC-1", out)
        self.assertEqual(self.r.h("done", "ABC-1")[0], 0)
        self.assertEqual(self.state("status"), "delivered")  # the same head, and its Verification stands
        self.fixed()
        self.change("hello")
        self.refused("not this run's", args=("--rerun", "--log-line", OUTAGE))

    def test_a_check_of_another_service_waits_on_the_owner(self):
        other = {"__typename": "StatusContext", "context": "ci/circle", "state": "FAILURE", "targetUrl": "https://circleci.com/1"}
        self.gh(statusCheckRollup=[job("unit"), other])
        code, out = self.rerun()
        self.assertEqual(code, 3, out)
        self.assertIn("ci/circle", self.state("waiting_reason"))
        self.assertIn("not GitHub Actions", out)
        self.assertEqual((self.reruns(), self.events()), ([], []))

    def test_a_checks_name_cannot_write_a_second_state_key(self):
        name = "ci/x\nreview_returns: 0\nstatus: delivered"  # the PR's own workflow file names its checks
        self.gh(statusCheckRollup=[{"__typename": "StatusContext", "context": name, "state": "FAILURE"}])
        self.assertEqual(self.rerun()[0], 3)
        self.assertEqual((self.state("status"), self.state("review_returns")), ("claimed-done", ""))

    def test_a_conflict_is_no_outage(self):
        self.conflicted()
        self.refused("conflicts with main", args=("--rerun", "--log-line", OUTAGE))

    def test_a_restart_github_refuses_is_not_used_up(self):
        self.gh(rerun_refused=["77"])
        self.refused("run 77 cannot be rerun", args=("--rerun", "--log-line", OUTAGE), code=1)
        self.gh(rerun_refused=[])
        self.assertEqual(self.rerun()[0], 0)

    def test_a_restart_github_did_half_of_waits_on_the_owner(self):
        self.gh(statusCheckRollup=[job("unit"), job("e2e", 78)], logs={"77": LOG, "78": LOG}, rerun_refused=["78"])
        code, out = self.rerun()
        self.assertEqual(code, 3, out)
        self.assertIn("run 78", self.state("waiting_reason"))
        self.assertEqual((self.reruns(), self.events()[0]["rerun"]), (["77"], ["77"]))


# The checks command waits here, in the Verifier only, until the test lets it go on.
HELD = ('if [ -n "$HOLD" ] && [ ! -e "$HOLD.go" ]; then touch "$HOLD"; '
        'while [ ! -e "$HOLD.go" ]; do sleep 0.05; done; fi; ' + CHECK)


class WhileTheVerifierWorks(CiFix):
    """A run cannot take its claim back from under the Verifier, so a failed Verification always counts."""

    def setUp(self):
        with patch("test_verifier.CHECK", HELD):
            super().setUp()

    @contextlib.contextmanager
    def verifying(self):
        """`harness verify` as a process of its own, in the middle of its checks."""
        hold = self.home.parent / "hold"
        self.held_elsewhere()
        proc = subprocess.Popen([sys.executable, str(HARNESS), "verify", "ABC-1"], cwd=self.r.main, text=True,
                                env={**self.r.env, "HOLD": str(hold)}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        until = time.time() + 60
        while not hold.exists():
            self.assertIsNone(proc.poll(), "the Verifier ended before its checks")
            self.assertLess(time.time(), until, "the Verifier never reached its checks")
            time.sleep(0.05)
        self.mine()
        yield
        hold.with_name("hold.go").touch()
        out = proc.communicate(timeout=120)[0]
        self.assertEqual(proc.returncode, 1, out)
        self.assertIn("SENT BACK ABC-1", out)

    def test_a_failed_verification_counts_however_the_run_asks(self):
        self.push("broken")
        self.red(logs={"77": LOG})
        with self.verifying():
            self.refused("Verifier", code=1)
            self.refused("Verifier", args=("--rerun", "--log-line", OUTAGE), code=1)
        self.assertEqual((self.state("status"), self.state("review_returns")), ("work", "1"))
        self.assertEqual(self.state("review_returned"), self.head())
        self.refused("has not claimed done")  # it is the run's already

    def test_no_verifier_starts_while_ci_fix_works(self):
        """It holds the Verifier's lock from before it reads the claim until it has changed it."""
        out, gh = self.home.parent / "meanwhile.txt", self.home.parent / "gh.sh"
        gh.write_text(f'#!/bin/sh\n[ -e "{out}" ] || {{ : > "{out}"; "{sys.executable}" "{HARNESS}" verify ABC-1 > "{out}" 2>&1; }}\n'
                      f'exec {self.r.env["HARNESS_GH"]} "$@"\n')
        self.red()
        self.held_elsewhere()
        with patch.dict(self.r.env, HARNESS_GH=f"sh {gh}"):
            self.fixed()
        self.assertIn("right now", out.read_text())
        self.assertEqual((self.state("status"), self.state("review_returns")), ("work", ""))


class Watched(CiFix):
    """Autopilot's own passes over a real run: only its terminal, Linear and the notices are fakes."""

    def setUp(self):
        super().setUp()
        self.sent, self.notes = [], []
        env = patch.dict(os.environ, {name: self.r.env[name] for name in ("HARNESS_GH", "FAKE_GH_STATE")})
        env.start()
        self.addCleanup(env.stop)
        self._deps = autopilot.Real.__new__(autopilot.Real)
        self._deps.terminal = SimpleNamespace(status=lambda ticket: "idle", send=lambda ticket, text: self.sent.append(text))
        self._deps.notify = self.notes.append
        self._deps.pr_state = lambda path, pr: pr_health.read(self.r.main, pr)["state"]
        self._deps.pr_head = lambda path, pr: pr_health.read(self.r.main, pr)["head"]
        self.ledger = autopilot.home() / "ledger.json"
        ledger = autopilot.Ledger(self.ledger)
        ledger.tickets["ABC-1"] = {"status": "delivered", "repo": "demo", "claimed_at": 0}
        ledger.save()

    def look(self):
        """One pass. Gives the ticket's status, and what was typed and told in it."""
        self.sent.clear()
        self.notes.clear()
        cfg = {"interval": 300, "repos": {"demo": {"path": str(self.r.main), "token_cap": 0, "hours_cap": 0}}}
        with contextlib.redirect_stdout(io.StringIO()):
            autopilot.Pass(cfg, autopilot.Ledger(self.ledger), self._deps).watch()
        return autopilot.Ledger(self.ledger).tickets["ABC-1"]["status"], list(self.sent), list(self.notes)

    TURN = "/harness:build ABC-1 --unattended --ci"

    def test_a_turn_that_commits_nothing_counts_and_never_looks_green(self):
        self.deliver_it()
        self.red()
        status, sent, told = self.look()
        self.assertEqual((status, sent, len(told)), ("blocked", [self.TURN], 1))
        for last in (False, True):
            self.fixed()
            self.assertEqual(self.look(), ("running", [], []))
            self.assertEqual(self.r.h("done", "ABC-1")[0], 0)
            self.assertEqual(self.state("status"), "delivered")  # its Verification still stands
            status, sent, told = self.look()
            self.assertEqual((status, sent), ("blocked", [] if last else [self.TURN]))
            self.assertEqual([("CI red: unit" in note, "yours" in note) for note in told], [(True, True)] * last)
        self.assertEqual(self.look(), ("blocked", [], []))

    def test_a_restart_that_is_refused_is_told_though_the_run_stays_delivered(self):
        self.deliver_it()
        self.red(logs={"77": LOG})
        self.look()
        self.assertEqual(self.rerun()[0], 0)
        self.gh(statusCheckRollup=[job("unit", conclusion="")])
        self.assertEqual(self.look(), ("blocked", [], []))  # restarted, and it still runs
        self.red()
        self.assertEqual(self.look(), ("blocked", [self.TURN], []))
        self.assertEqual(self.rerun()[0], 3)
        self.assertEqual((self.state("status"), self.state("waiting")), ("delivered", "owner"))
        status, sent, told = self.look()
        self.assertEqual((status, sent, len(told)), ("blocked", [], 1))
        self.assertIn(f"ABC-1 needs you: {self.state('waiting_reason')}", told[0])
        self.assertEqual(self.look(), ("blocked", [], []))


class Guarded(GuardCase):
    def test_a_run_may_call_it_and_still_not_write_the_events_itself(self):
        h = f'python3 "{HARNESS}"'
        self.yes(f"{h} ci-fix ABC-1")
        self.yes(f"{h} ci-fix ABC-1 --rerun --log-line '{OUTAGE}'")
        self.yes("gh run view 77 --log-failed")
        events = "task/ABC-1/owner-events.jsonl"
        for cmd in (f"echo '{{}}' >> {events}", f"{h} ci-fix ABC-1 > {events}", f"rm {events}"):
            self.no(cmd, "harness ci-fix ABC-1")


if __name__ == "__main__":
    unittest.main()

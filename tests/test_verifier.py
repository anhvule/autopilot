"""The Verifier decides delivery from the PR head and the base, never from the run folder (ADR 0007)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

from support import AGENT_ENVS, CONFIG, FAKE_CLAUDE, HARNESS, Repo, remembered
from test_harness import PASSING_TEST, LifecycleBase

sys.path.insert(0, str(HARNESS.parent))
import core  # noqa: E402
import keychain  # noqa: E402
import verification  # noqa: E402
from adapters import api  # noqa: E402

# Fails when the tree holds a file named `broken`; the failing test is named, so a Known-red can be compared.
CHECK = ("python3 -c \"import os,sys; bad=os.path.exists('broken'); print('Ran 3 tests'); "
         "print('FAILED test_x.py::test_a - boom') if bad else None; sys.exit(bad)\"")


class Claimed(LifecycleBase):
    """A run that reached `done`, held by a process that is not the one that verifies."""
    files: dict = {}

    def setUp(self):
        self.r = Repo(test_cmd=CHECK, files=self.files)
        self.addCleanup(self.r.close)
        base = Path(self.r.tmp.name).resolve()
        self.home, self.plan = Path(self.r.env["HARNESS_HOME"]), base / "reviewers.json"
        for name in AGENT_ENVS:
            self.r.env.pop(name, None)
        self.r.env.update(HARNESS_CLAUDE=str(FAKE_CLAUDE), FAKE_CLAUDE=str(self.plan))
        env = patch.dict(os.environ, {"HARNESS_HOME": str(self.home), "PATH": self.r.env["PATH"]})
        env.start()
        self.addCleanup(env.stop)

    def claim(self):
        out = self.claimed_done()
        self.held_elsewhere()
        return out

    @remembered
    def claimed_done(self):
        self.deliver(self.start())
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        return out

    def held_elsewhere(self):
        """The run belongs to another live process, as when Autopilot or the owner starts the Verifier."""
        proc = self.other_process()
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)

    def other_process(self):
        proc = subprocess.Popen(["sleep", "300"])
        started = subprocess.run(["ps", "-o", "lstart=", "-p", str(proc.pid)], capture_output=True, text=True,
                                 env={**os.environ, "LC_ALL": "C"}).stdout.strip()
        (self.r.run_dir / ".lock").write_text(
            f"pid: {proc.pid}\nstarted: {started}\nsession_pid: {proc.pid}\nsession_started: {started}\n")
        return proc

    def verify(self, *args):
        return self.r.h("verify", "ABC-1", *args)

    def reclaim(self):
        """The run claims done again, as after a claim the Verifier sent back. Its own gates are not what is tested."""
        self.r.force_state(status="claimed-done", review_returns="", waiting="", review_cap_head="", review_cap_by="")

    def state(self, key):
        return self.r.h("state", "ABC-1", "--get", key)[1].strip()

    def push(self, rel, text="x\n"):
        """Commit and push from the run's worktree, as a run can at any time. Returns the PR head."""
        self.r.write(rel, text)
        head = self.r.commit(rel)
        self.r.sh("git", "-C", str(self.r.root), "push", "-q", "origin", "HEAD")
        return head

    def gh(self, **values):
        self.r.gh_state.write_text(json.dumps({**json.loads(self.r.gh_state.read_text()), **values}))

    def head(self):
        return self.r.sh("git", "-C", str(self.r.root), "rev-parse", "HEAD")

    def record(self):
        return verification.load(self.r.main, "ABC-1", self.head())

    def overstated(self):
        """What the last Verification of this head says the run called passed, and is not."""
        return [(row["kind"], row["what"]) for row in self.record()["overstated"]]

    def card(self):
        return json.loads((self.r.run_dir / "scorecard.json").read_text())


class Delivery(Claimed):
    def test_done_is_a_claim_and_a_passing_verification_delivers_it(self):
        out = self.claim()
        self.assertIn("CLAIM only", out)
        self.assertEqual((self.state("status"), self.state("delivered")), ("claimed-done", ""))
        self.assertTrue(json.loads(self.r.h("state", "ABC-1", "--json")[1])["done"])
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertIn("PASS test", out)
        self.assertEqual(self.state("status"), "delivered")
        self.assertTrue(self.state("delivered"))
        record = self.record()
        self.assertEqual((record["result"], record["config"], record["checks"][0]["tests_ran"]), ("pass", "origin/main", 3))
        self.assertTrue(json.loads((self.r.run_dir / "scorecard.json").read_text())["delivered"])
        self.assertFalse((self.r.main / ".worktrees" / "_verify-ABC-1").exists())
        # `done` on the verified head keeps it delivered.
        self.assertEqual(self.r.h("done", "ABC-1")[0], 0)
        self.assertEqual(self.state("status"), "delivered")

    def test_a_forged_checks_result_and_status_fail(self):
        self.claim()
        head = self.push("broken")
        checks = self.r.run_dir / "verify" / "checks.json"
        checks.write_text(json.dumps({**json.loads(checks.read_text()), "ok": True, "build": head}))
        self.r.force_state(status="delivered", delivered="2026-01-01T00:00:00+00:00")
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("test failed on the PR head", out)
        self.assertIn("OVERSTATED", out)
        self.assertEqual((self.state("status"), self.state("delivered")), ("work", ""))
        self.assertIn("SENT BACK", out)
        self.assertEqual(self.record()["result"], "fail")
        self.assertEqual(self.overstated(), [("check", "test")])
        self.assertIsNone(verification.passing(self.r.main, "ABC-1", head))

    def test_a_failure_on_a_head_the_run_did_not_push_is_not_the_runs_claim(self):
        self.claim()
        other = Path(self.r.tmp.name) / "owner"
        self.r.sh("git", "clone", "-q", "-b", "harness/abc-1", str(self.r.origin), str(other))
        (other / "broken").write_text("x")
        self.r.sh("git", "add", "broken", cwd=other)
        self.r.sh("git", "commit", "-q", "-m", "by the owner", cwd=other)
        self.r.sh("git", "push", "-q", cwd=other)
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("test failed on the PR head", out)
        self.assertNotIn("OVERSTATED", out)
        self.assertEqual(self.card()["overstated"], [])

    def test_a_check_that_says_the_machine_failed_is_not_a_false_claim(self):
        self.claim()
        flaky = CONFIG.replace("{test}", json.dumps("python3 -c \"print('failure-class: ENV_BLOCKED'); exit(1)\""))
        (self.r.main / ".harness" / "config.toml").write_text(flaky)
        self.r.sh("git", "commit", "-q", "-am", "blocked")
        self.r.sh("git", "push", "-q", "origin", "main")
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.overstated(), [])


class Scorecards(Claimed):
    """A Scorecard takes from the passing Verification what the Verifier decided (gate integrity ticket 26)."""

    NUMBERS = ("evidence", "items", "proven", "run_attested", "not_verified", "known_red", "tests")

    def numbers(self):
        return {key: self.card().get(key) for key in self.NUMBERS}

    def forge_card(self):
        """Proof rows and a check result only a run would write, after it claimed."""
        rows = self.r.run_dir / "verify" / "proofs.jsonl"
        with rows.open("a") as f:
            f.write("".join(json.dumps({"item": f"A{n}", "result": "pass", "method": "unit"}) + "\n" for n in (7, 8, 9)))
        self.assertEqual(self.r.h("scorecard", "ABC-1")[0], 0)

    def test_its_numbers_are_the_runs_until_a_pass_and_the_verifiers_after_it(self):
        self.claim()
        self.assertEqual((self.card()["evidence"], self.card()["items"]), ("run", 2))
        self.forge_card()
        self.assertEqual((self.card()["evidence"], self.card()["items"]), ("run", 5))
        self.assertEqual(self.verify()[0], 0)
        decided = {"evidence": "verification", "items": 2, "proven": 2, "run_attested": 0, "not_verified": 0,
                   "known_red": [], "tests": {"head": 3, "base": 3}}
        self.assertEqual(self.numbers(), decided)
        self.forge_card()
        self.assertEqual(self.numbers(), decided)
        self.assertEqual(self.card()["verified_head"], self.head())
        # Cleanup takes the worktree away, and the archived run still stands on its Verification.
        self.gh(state="MERGED")
        self.assertEqual(self.r.h("cleanup", "ABC-1")[0], 0)
        card = json.loads((self.r.main / "task" / "_archive" / "ABC-1" / "scorecard.json").read_text())
        self.assertEqual((card["evidence"], card["items"]), ("verification", 2))

    def test_an_altered_verification_a_new_commit_or_a_fix_ends_it(self):
        self.claim()
        self.assertEqual(self.verify()[0], 0)
        path = verification.record_path(self.r.main, "ABC-1", self.head())
        kept = path.read_text()
        path.write_text(kept.replace('"result": "PASS"', '"result": "KNOWN-RED"'))
        self.r.h("scorecard", "ABC-1")
        self.assertEqual(self.card()["evidence"], "run")
        path.write_text(kept)
        self.r.h("scorecard", "ABC-1")
        self.assertEqual(self.card()["evidence"], "verification")
        self.assertEqual(self.r.owner("fix", "rounds wrong", "--layer", "review")[0], 0)
        self.assertEqual((self.card()["evidence"], self.card()["grade"]), ("run", "C"))
        (self.r.run_dir / "owner-events.jsonl").unlink()
        self.r.write("more.py", "x\n")
        self.r.commit("more.py")
        self.r.h("scorecard", "ABC-1")
        self.assertEqual(self.card()["evidence"], "run")

    def test_an_overstated_claim_is_kept_after_the_fix_and_lowers_no_grade(self):
        self.claim()
        self.push("broken")
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("OVERSTATED check test: the run called it passed, and here: exit 1", out)
        bad = self.head()
        [row] = self.card()["overstated"]
        self.assertEqual((row["layer"], row["kind"], row["what"], row["head"]), ("run", "check", "test", bad))
        self.r.sh("git", "-C", str(self.r.root), "rm", "-q", "broken")
        self.r.sh("git", "-C", str(self.r.root), "commit", "-q", "-m", "fixed")
        self.r.sh("git", "-C", str(self.r.root), "push", "-q", "origin", "HEAD")
        self.reclaim()
        self.assertEqual(self.verify()[0], 0)
        card = self.card()
        self.assertEqual((card["evidence"], card["grade"], card["escapes"]), ("verification", "A", []))
        self.assertEqual([row["head"] for row in card["overstated"]], [bad])
        out = self.r.h("scoreboard")[1]
        self.assertIn("verified 1 · unverified 0 · overstated 1", out)
        self.assertIn("escapes 0", out)
        self.assertIn(f"OVERSTATED ABC-1 check test at {bad[:12]}: exit 1", out)

    def test_a_config_the_run_edited_is_not_used(self):
        self.claim()
        self.push("broken")
        easy = CONFIG.replace("{test}", json.dumps("python3 -c \"print('Ran 3 tests')\""))
        (self.r.main / ".harness" / "config.toml").write_text(easy)
        self.push(".harness/config.toml", easy)
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("checks from origin/main", out)

    def test_a_base_the_run_chose_is_not_used(self):
        self.claim()
        easy = CONFIG.replace('base = "main"', 'base = "easy"').replace(
            "{test}", json.dumps("python3 -c \"print('Ran 3 tests')\""))
        self.push(".harness/config.toml", easy)
        self.r.sh("git", "-C", str(self.r.root), "push", "-q", "origin", "HEAD:refs/heads/easy")
        (self.r.main / ".harness" / "config.toml").write_text(easy)
        self.gh(base="easy")
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("the PR targets easy, not main", out)

    def test_another_tickets_pr_is_refused(self):
        self.claim()
        self.r.sh("git", "push", "-q", "origin", "main:refs/heads/harness/abc-9")
        self.gh(head="harness/abc-9")
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("it is not this ticket's PR", out)

    def test_a_pr_whose_head_is_not_this_repos_branch_is_refused(self):
        self.claim()
        self.gh(headRefOid=self.r.sh("git", "rev-parse", "origin/main"))
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("the PR head is not origin/harness/abc-1", out)

    def test_uncommitted_and_unpushed_work_is_not_what_is_checked(self):
        self.claim()
        head = self.head()
        self.r.write("broken", "x\n")
        self.assertEqual(self.verify()[0], 0)
        self.r.commit("broken")
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertIn(head[:12], out)

    def test_zero_tests_fail(self):
        self.claim()
        zero = CONFIG.replace("{test}", json.dumps("python3 -c \"print('Ran 0 tests')\""))
        (self.r.main / ".harness" / "config.toml").write_text(zero)
        self.r.sh("git", "commit", "-q", "-am", "zero")
        self.r.sh("git", "push", "-q", "origin", "main")
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("0 tests ran", out)

    def test_a_command_that_needs_the_runs_server_fails_and_says_so(self):
        self.claim()
        served = CONFIG.replace("{test}", json.dumps("curl http://127.0.0.1:{port}/"))
        (self.r.main / ".harness" / "config.toml").write_text(served)
        self.r.sh("git", "commit", "-q", "-am", "served")
        self.r.sh("git", "push", "-q", "origin", "main")
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("no server the Verifier can start here has one", out)

    def test_a_solo_repo_needs_no_approval_and_its_base_wins_over_one(self):
        config = self.r.main / ".harness" / "config.toml"
        good = config.read_text()
        config.write_text(good.replace("Ran 3 tests", "Ran 9 tests"))
        self.assertEqual(self.r.h("approve-config")[0], 0)
        config.write_text(good)
        self.claim()
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertNotIn("DIFFERS", out)
        record = self.record()
        self.assertEqual((record["config"], record["config_differs"], record["checks"][0]["tests_ran"]),
                         ("origin/main", [], 3))


class TeamRepo(Claimed):
    """The base has no config. The Verifier takes the copy the owner approved, and never the main checkout's file."""

    def setUp(self):
        super().setUp()
        self.config = self.r.main / ".harness" / "config.toml"
        self.team()
        self.good = self.config.read_text()
        self.easy = CONFIG.replace("{test}", json.dumps("python3 -c \"print('Ran 3 tests')\""))

    @remembered
    def team(self):
        self.r.sh("git", "rm", "-rq", "--cached", ".harness")
        self.r.sh("git", "commit", "-q", "-m", "team repo")
        self.r.sh("git", "push", "-q", "origin", "main")
        with (self.r.main / ".git" / "info" / "exclude").open("a") as f:
            f.write(".harness/\n")

    @remembered
    def approve(self):
        code, out = self.r.h("approve-config")
        self.assertEqual(code, 0, out)
        return out

    def claim_unapproved(self):
        """A claim with nothing approved. No run starts that way, so the approval goes once the run has claimed."""
        self.approve()
        self.claim()
        verification.config_path(self.r.main).unlink()

    def not_verified(self, words):
        """Refused for a reason that is the owner's to settle: no pass, and nothing goes back to the run."""
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn(words, out)
        self.assertIn("harness approve-config", out.strip().splitlines()[-1])  # the line Autopilot shows
        self.assertIsNone(self.record())
        self.assertEqual((self.state("status"), self.state("review_returns")), ("claimed-done", ""))

    def test_the_approved_copy_is_used_and_the_verification_says_so(self):
        self.approve()
        self.claim()
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertNotIn("DIFFERS", out)
        self.assertIn("the copy the owner approved", self.record()["config"])
        self.assertEqual(self.record()["config_differs"], [])

    def test_a_run_that_edits_the_check_commands_fails(self):
        self.approve()
        self.claim()
        self.push("broken")
        self.config.write_text(self.easy)
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("test failed on the PR head", out)
        self.assertIn("DIFFERS", out)
        self.assertTrue([line for line in self.record()["config_differs"] if line.startswith("+test = ")])
        # The owner says yes to that very edit: only now does it count.
        self.assertIn("+test = ", self.approve())
        self.reclaim()
        code, out = self.verify()
        self.assertEqual(code, 0, out)

    def test_a_missing_config_file_does_not_stop_the_approved_copy(self):
        self.approve()
        self.claim()
        self.config.unlink()
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertIn("cannot be read", self.record()["config_differs"][0])

    def test_nothing_approved_or_an_altered_copy_does_not_pass(self):
        self.claim_unapproved()
        self.not_verified("no copy of .harness/config.toml is approved")
        self.approve()
        stored = verification.config_path(self.r.main)
        text = stored.read_text()
        stored.write_text(text.replace("Ran 3 tests", "Ran 4 tests"))
        self.not_verified("does not match its keyed hash")
        self.assertIn("counts as new", self.approve())
        self.assertEqual(self.verify()[0], 0)

    def test_a_record_of_another_kind_or_repo_is_not_an_approval(self):
        path = verification.config_path(self.r.main)
        contract = verification.approve_contract(self.r.main, "ABC-1", self.easy, "owner")
        path.write_text(contract.read_text())
        self.assertEqual(verification.approved_config(self.r.main), "")
        other = verification.approve_config(self.r.main.parent / "other", self.easy)
        path.write_text(other.read_text())
        self.assertEqual(verification.approved_config(self.r.main), "")

    def test_a_base_only_the_run_names_is_not_used(self):
        """The run pushes a branch with an easy config and calls it the base."""
        self.claim_unapproved()
        self.push("broken")
        easy = self.easy.replace('base = "main"', 'base = "easy"')
        self.r.write(".harness/config.toml", easy)
        self.r.sh("git", "-C", str(self.r.root), "add", "-f", ".harness/config.toml")
        self.r.sh("git", "-C", str(self.r.root), "commit", "-q", "-m", "easy")
        self.r.sh("git", "-C", str(self.r.root), "push", "-q", "origin", "HEAD", "HEAD:refs/heads/easy")
        self.config.write_text(easy)
        self.gh(base="easy")
        self.not_verified("origin/main has no .harness/config.toml")
        self.config.write_text(self.good)
        self.approve()
        self.config.write_text(easy)
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("the PR targets easy, not main", out)

    def test_a_config_committed_on_the_approved_base_wins(self):
        """A repo whose default branch has no config yet, and whose base is another branch."""
        committed = self.good.replace('base = "main"', 'base = "develop"')
        self.r.sh("git", "checkout", "-q", "-b", "develop")
        self.config.write_text(committed)
        self.r.sh("git", "add", "-f", ".harness/config.toml")
        self.r.sh("git", "commit", "-q", "-m", "config")
        self.r.sh("git", "push", "-q", "origin", "develop")
        self.claim_unapproved()
        self.not_verified("origin/main has no .harness/config.toml")
        self.approve()
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertEqual((self.record()["config"], self.record()["base"]), ("origin/develop", "develop"))

    def test_only_the_owner_approves_and_sees_what_changed(self):
        def refused(words):
            code, out = self.r.h("approve-config")
            self.assertEqual(code, 1, out)
            self.assertIn(words, out)
            self.assertEqual(verification.approved_config(self.r.main), "")
        self.r.env["CLAUDECODE"] = "1"
        refused("$CLAUDECODE is set")
        del self.r.env["CLAUDECODE"]
        self.approve()  # no run starts without one
        self.start()  # this test's own process now holds ABC-1
        verification.config_path(self.r.main).unlink()
        refused("which holds ABC-1")
        self.held_elsewhere()
        self.assertIn("+[commands]", self.approve())
        self.assertIn("APPROVED already", self.approve())
        self.config.write_text(self.good + "# \x1b[2K\n")
        self.assertEqual(self.r.h("approve-config")[0], 2)  # not valid TOML
        self.config.write_text(self.good + "[done]\nextra = ['true']\n")
        out = self.approve()
        self.assertIn("+extra = ['true']", out)
        self.assertNotIn("+[commands]", out)
        self.config.write_text("")
        self.assertEqual(self.r.h("approve-config")[0], 2)

    def test_doctor_and_bootstrap_say_what_is_not_approved(self):
        said = "WARN approved config"
        code, out = self.r.h("bootstrap", "--policy", "team")
        self.assertEqual(code, 0, out)
        self.assertIn("UNAPPROVED no copy of .harness/config.toml is approved", out)
        self.assertIn(f"{said} — no copy of .harness/config.toml is approved", self.r.h("doctor")[1])
        self.approve()
        self.assertNotIn(said, self.r.h("doctor")[1])
        code, out = self.r.h("bootstrap", "--policy", "team", "--set", "commands.lint=true")
        self.assertIn("UNAPPROVED the approved copy is behind", out)
        self.assertIn(f"{said} — the approved copy is behind", self.r.h("doctor")[1])
        self.assertIn('+lint = "true"', self.approve())
        self.assertNotIn("UNAPPROVED", self.r.h("bootstrap", "--policy", "solo")[1])
        self.assertNotIn(said, self.r.h("doctor")[1])


class KnownRed(Claimed):
    files = {"broken": "the base is red\n"}

    def setUp(self):
        super().setUp()
        self.start()
        self.assertEqual(self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(self.r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                                  "--note", "README.md:1")[0], 0)
        self.held_elsewhere()
        self.r.sh("git", "-C", str(self.r.root), "push", "-q", "origin", "HEAD")
        self.r.gh_state.write_text(json.dumps({"url": "https://x/1", "state": "OPEN", "isDraft": True,
                                               "head": "harness/abc-1", "base": "main", "body": ""}))
        self.r.force_state(status="claimed-done", pr="https://x/1")

    def test_a_failure_the_base_has_too_is_known_red(self):
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertIn("KNOWN-RED test", out)


class Proofs(Claimed):
    """The Verifier runs each Proof's command again on the PR head."""

    def forge(self, item, **values):
        """Append the row a run could write by hand: the item's last row, with these values changed."""
        path = self.r.run_dir / "verify" / "proofs.jsonl"
        last = [row for row in map(json.loads, path.read_text().splitlines()) if row["item"] == item][-1]
        with path.open("a") as f:
            f.write(json.dumps({**last, **values}) + "\n")

    def retag(self, item, old, new):
        path = self.r.run_dir / "intent.md"
        path.write_text(path.read_text().replace(f"- {item} [{old}]", f"- {item} [{new}]"))

    def body(self, old, new):
        text = json.loads(self.r.gh_state.read_text())["body"]
        self.assertIn(old, text)
        self.gh(body=text.replace(old, new))

    def proof(self, item):
        return next(row for row in self.record()["proofs"] if row["item"] == item)

    def fails(self, words):
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn(words, out)
        self.assertEqual(self.state("status"), "work")
        self.reclaim()
        return out

    def test_each_proof_is_replayed_and_kept_in_the_verification(self):
        self.claim()
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertEqual([(row["item"], row["result"]) for row in self.record()["proofs"]],
                         [("A1", "PASS"), ("A2", "PASS")])
        self.assertEqual(self.record()["run_attested"], [])

    def test_a_proof_whose_command_fails_on_the_pr_head_names_the_item(self):
        self.r.write("test_greet.py", """\
            import unittest, greet
            class T(unittest.TestCase):
                def test_hi(self):
                    self.assertEqual(greet.greet(), "hi")
            """, root=self.r.main)
        self.r.sh("git", "add", "test_greet.py")
        self.r.sh("git", "commit", "-q", "-m", "test")
        self.r.sh("git", "push", "-q", "origin", "main")
        config = self.r.main / ".harness" / "config.toml"
        config.write_text(config.read_text().replace("Ran (\\\\d+) tests", "Ran (\\\\d+) tests?"))
        self.r.sh("git", "commit", "-q", "-am", "count one test")
        self.r.sh("git", "push", "-q", "origin", "main")
        self.claim()
        # The run's own path, as it is often typed. The replay has to run in the Verifier's tree.
        cmd = f"cd {self.r.root} && python3 -m unittest test_greet"
        self.assertEqual(self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", cmd)[0], 0)
        self.held_elsewhere()
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.push("greet.py", 'def greet():\n    return "bye"\n')
        self.r.write("greet.py", 'def greet():\n    return "hi"\n')  # the run's own tree still passes
        out = self.fails("A1: the Proof does not hold on the PR head: exit 1")
        self.assertIn("PASS A2", out)
        self.assertEqual(self.overstated(), [("proof", "A1")])
        self.forge("A1", replay=cmd)  # by hand, with the run's own tree named
        self.fails("A1: the Proof does not hold on the PR head: exit 1")

    def test_a_forged_row_for_a_test_that_does_not_exist_fails(self):
        self.claim()
        for cmd in ("python3 -m unittest test_nowhere", "python3 -c \"print('Ran 0 tests')\""):
            self.forge("A1", cmd=cmd, replay=cmd)
            self.fails("A1: the Proof does not hold on the PR head")
            self.assertEqual(self.proof("A1")["result"], "FAIL")

    def test_a_row_that_proves_nothing_fails(self):
        self.claim()
        for values, words in (({"cmd": "echo Ran 3 tests", "replay": ""}, "its command checks nothing"),
                              ({"result": "fail"}, "the run itself recorded a failure"),
                              ({"method": "device", "cmd": "", "replay": ""}, "it is planned as [unit] and recorded as [device]")):
            self.forge("A1", **values)
            self.fails(f"A1: the Proof does not hold on the PR head: {words}")
            # The other two are rows the run did not call a pass of this item.
            self.assertEqual(self.overstated(), [("proof", "A1")] if "checks nothing" in words else [])
            self.forge("A1", result="pass", method="unit")

    def test_a_proof_this_machine_could_not_run_is_no_false_claim(self):
        self.claim()
        for cmd, words in (("test -n \"$NOT_SET_ANYWHERE\" && echo Ran 3 tests", "not set where the Verifier runs"),
                           ("python3 -c \"print('Ran 3 tests'); print('failure-class: ENV_BLOCKED'); exit(1)\"", "exit 1")):
            self.forge("A1", cmd=cmd, replay=cmd)
            self.verify()
            self.assertEqual(self.overstated(), [])
            self.assertIn(words, self.proof("A1")["why"])
            self.assertEqual(self.proof("A1")["result"], "FAIL")
            self.assertTrue(self.proof("A1")["log"])
            self.reclaim()

    def test_an_item_without_a_row_and_two_items_on_one_command_fail(self):
        self.claim()
        path = self.r.run_dir / "verify" / "proofs.jsonl"
        rows = path.read_text()
        path.write_text(rows.splitlines()[0] + "\n")
        self.fails("A2: the run recorded no Proof")
        path.write_text(rows)
        self.retag("A2", "static", "unit")
        self.forge("A2", method="unit", cmd=PASSING_TEST, replay=PASSING_TEST)
        self.fails("A1 and A2 rest on the same command")
        path.write_text("not json\n")
        self.fails("the run's Proofs cannot be read")

    def test_a_static_proof_has_to_cite_the_lines_on_the_pr_head(self):
        self.claim()
        self.push("README.md", "other\nSee greet.\n")
        self.fails("A2: the Proof does not hold on the PR head: changed since the run read it: README.md:1")
        self.assertEqual(self.overstated(), [("proof", "A2")])
        self.forge("A2", note="gone.md:4", cites=[])
        self.fails("not on the PR head: gone.md:4")

    def test_what_cannot_be_replayed_is_run_attested_and_the_pr_has_to_say_so(self):
        self.claim()
        for method, values, why in (("device", {}, "a device result cannot be replayed"),
                                    ("tx", {}, "a tx result cannot be replayed"),
                                    ("sim", {}, "a sim result cannot be replayed"),
                                    ("api", {"cmd": 'python3 "/x/harness.py" api probe ABC-1 /'}, "a live probe"),
                                    ("api", {"cmd": "curl http://127.0.0.1:1/"}, "no server of its own"),
                                    ("api", {"cmd": "curl -H 'X-Key: ***' http://127.0.0.1:1/"}, "held a secret"),
                                    ("mock:low", {}, "with no command to replay")):
            with self.subTest(method=method, why=why):
                self.retag("A1", "unit", method)
                self.forge("A1", method=method, evidence="shot.png", **{"cmd": "", "replay": "", **values})
                out = self.fails("`## Proof` must say A1 is Run-attested")
                self.assertIn(f"RUN-ATTESTED A1 [{method}]", out)
                self.assertIn(why, self.proof("A1")["why"])
                self.assertEqual((self.record()["run_attested"], self.overstated()), (["A1"], []))
                self.retag("A1", method, "unit")
        self.retag("A1", "unit", "device")
        self.forge("A1", method="device", cmd="", replay="")
        self.body("A1 unit — test passes", "A1 device — PASS · Run-attested")
        code, out = self.verify()
        self.assertEqual(code, 0, out)

    def test_a_run_attested_item_on_a_risk_area_raises_review_depth(self):
        self.claim()
        self.retag("A1", "unit", "device, risk:auth")
        self.forge("A1", method="device", cmd="", replay="")
        self.body("A1 unit — test passes", "A1 device — Run-attested")
        self.assertIn("Review depth: skim", json.loads(self.r.gh_state.read_text())["body"])
        self.fails("Review depth must be `read the risky files` or higher: A1 is Run-attested on a Risk area")
        self.body("Review depth: skim", "Review depth: read the risky files")
        self.assertEqual(self.verify()[0], 0)

    def test_an_item_that_is_not_verified_is_listed_and_not_called_a_pass(self):
        self.claim()
        self.forge("A2", result="not-verified", note="the build strips it")
        self.assertEqual(self.verify()[0], 0)
        self.assertEqual((self.proof("A2")["result"], self.proof("A2")["why"]), ("NOT-VERIFIED", "the build strips it"))
        self.body("A2 static — README line", "A2 static — PASS")
        self.fails("shows A2 as PASS, and it is not verified")

    def test_the_runs_own_pr_check_index_and_depth_say_run_attested(self):
        self.deliver(self.start())
        self.retag("A1", "unit", "device, risk:auth")
        shot = self.r.run_dir / "verify" / "shot.png"
        shot.write_text("x")
        code, out = self.r.h("prove", "ABC-1", "A1", "--method", "device", "--result", "pass", "--evidence", str(shot))
        self.assertEqual(code, 0, out)
        self.assertIn("RUN-ATTESTED A1", out)
        self.assertIn("PASS (Run-attested)", self.r.h("verify-index", "ABC-1")[1])
        self.assertIn("Review depth: read the risky files", self.r.h("risk", "ABC-1")[1])
        body = self.r.run_dir / "pr-body.md"
        text = body.read_text().split("## Risk")[0]
        body.write_text(text)
        code, out = self.r.h("pr", "ABC-1", "--title", "t", "--body-file", str(body))
        self.assertEqual(code, 1, out)
        self.assertIn("must say A1 is Run-attested", out)
        body.write_text(text.replace("A1 unit — test passes", "A1 device — PASS, Run-attested"))
        code, out = self.r.h("pr", "ABC-1", "--title", "t", "--body-file", str(body))
        self.assertEqual(code, 0, out)


# Answers with what its own tree says, read once at the start.
SERVER = """\
import http.server, sys
said = open("said.txt").read().encode()
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(said)
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
"""


# The first start finds its port taken: another process binds it, as another repo's run can between check and bind.
TAKEN = """\
import pathlib, socket, subprocess, sys, time
flag = pathlib.Path(__file__).with_name("taken.txt")
port = int(sys.argv[1])
if not flag.exists():
    flag.write_text(str(port))
    subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    while socket.socket().connect_ex(("127.0.0.1", port)):
        time.sleep(0.05)
exec(open("serve.py").read())
"""


class PortRace(unittest.TestCase):
    def test_a_port_another_process_took_first_is_not_waited_for(self):
        r = Repo(files={"serve.py": SERVER, "taken.py": TAKEN, "said.txt": "hi\n"})
        self.addCleanup(r.close)
        config = r.main / ".harness" / "config.toml"
        config.write_text(f'[adapter]\nname = "api"\n\n[api]\nserver = "{sys.executable} taken.py {{port}}"\n'
                          + config.read_text())
        r.sh("git", "commit", "-q", "-am", "api")
        r.sh("git", "push", "-q", "origin", "main")
        self.assertEqual(r.h("init", "ABC-1")[0], 0)
        self.addCleanup(lambda: subprocess.run(["pkill", "-f", f"http.server {(r.root / 'taken.txt').read_text()} "]))
        self.addCleanup(lambda: r.h("api", "server", "stop", "ABC-1"))
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        taken = (r.root / "taken.txt").read_text()
        self.assertIn(f"PORT {taken} was taken by another process", out)
        self.assertNotEqual(r.h("state", "ABC-1", "--get", "api_port")[1].strip(), taken)


    def test_two_repos_that_start_at_once_each_get_their_own_server(self):
        slow = "import time; time.sleep(0.5)\n" + SERVER  # it binds late, so the port looks free to both
        repos = []
        for said in ("one", "two", "three"):
            r = Repo(files={"serve.py": slow, "said.txt": said})
            self.addCleanup(r.close)
            config = r.main / ".harness" / "config.toml"
            config.write_text(f'[adapter]\nname = "api"\n\n[api]\nserver = "{sys.executable} serve.py {{port}}"\n'
                              + config.read_text())
            r.sh("git", "commit", "-q", "-am", "api")
            r.sh("git", "push", "-q", "origin", "main")
            self.assertEqual(r.h("init", "ABC-1")[0], 0)
            self.addCleanup(r.h, "api", "server", "stop", "ABC-1")
            r.env["TMPDIR"] = str(r.main.parent)  # as two agent sessions have
            repos.append((said, r))
        starts = [subprocess.Popen([sys.executable, str(HARNESS), "api", "server", "start", "ABC-1"], cwd=r.main, env=r.env,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for _, r in repos]
        for start in starts:
            out = start.communicate()[0]
            self.assertEqual(start.returncode, 0, out)
        for said, r in repos:
            port = r.h("state", "ABC-1", "--get", "api_port")[1].strip()
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as answer:
                self.assertEqual(answer.read().decode(), said)


class ServerProofs(Claimed):
    """An `api` Proof is replayed against a server the Verifier starts on the PR head."""
    files = {"serve.py": SERVER, "said.txt": "hi\n"}

    def setUp(self):
        super().setUp()
        config = self.r.main / ".harness" / "config.toml"
        config.write_text(f'[adapter]\nname = "api"\n\n[api]\nserver = "{sys.executable} serve.py {{port}}"\n'
                          'redact_env = ["GREET_TOKEN"]\n' + config.read_text())
        self.r.sh("git", "commit", "-q", "-am", "api")
        self.r.sh("git", "push", "-q", "origin", "main")
        self.r.env["GREET_TOKEN"] = "a-secret-value"
        self.start()
        (self.r.run_dir / "intent.md").write_text("# ABC-1 intent\n\n## Acceptance\n- A1 [api] GET / says hi\n")
        code, out = self.r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.addCleanup(lambda: self.r.h("api", "server", "stop", "ABC-1"))
        self.port = self.state("api_port")
        # The run's port written out, and a token by its variable: what a run often types.
        self.cmd = f'curl -fsS -H "Authorization: Bearer $GREET_TOKEN" http://127.0.0.1:{self.port}/ | grep hi'
        code, out = self.r.h("prove", "ABC-1", "A1", "--method", "api", "--cmd", self.cmd)
        self.assertEqual(code, 0, out)
        self.held_elsewhere()
        self.r.sh("git", "-C", str(self.r.root), "push", "-q", "origin", "HEAD")
        self.r.gh_state.write_text(json.dumps({"url": "https://x/1", "state": "OPEN", "isDraft": True, "base": "main",
                                               "head": "harness/abc-1", "body": "## Proof\n- A1 api — PASS\n"}))
        self.r.force_state(status="claimed-done", pr="https://x/1")

    def test_the_replay_asks_the_pr_heads_server_and_not_the_runs(self):
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        row = self.record()["proofs"][0]
        self.assertEqual(row["result"], "PASS")
        self.assertIn("Bearer $GREET_TOKEN", row["cmd"])
        self.assertIn("127.0.0.1:{port}/", row["cmd"])
        self.push("said.txt", "bye\n")  # the run's own server still says hi
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("A1: the Proof does not hold on the PR head: exit 1", out)
        self.assertIn("SERVER up", self.r.h("api", "server", "status", "ABC-1")[1])
        self.assertEqual(self.state("api_port"), self.port)
        ledger = (self.r.main / ".harness" / "ports.ledger").read_text()
        self.assertNotIn("ABC-1-verify", ledger)

    def test_a_call_to_another_local_server_is_not_a_replay(self):
        path = self.r.run_dir / "verify" / "proofs.jsonl"
        row = json.loads(path.read_text())
        hidden = self.cmd.replace("curl", f"P={self.port}; curl", 1).replace(f":{self.port}/", ":$P/")
        path.write_text(json.dumps({**row, "replay": hidden}) + "\n")
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("no answer from the server the Verifier started", out)

    def test_a_server_that_does_not_start_fails_and_keeps_its_log(self):
        self.push("serve.py", "raise SystemExit('no such module')\n")
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("its server did not start on the PR head", out)
        self.assertIn("no such module", next(self.home.rglob("server.log")).read_text())


class MockProofs(Claimed):
    def test_a_mock_proof_with_a_command_runs_against_the_verifiers_own_mock(self):
        pack = self.r.main / ".harness" / "mock" / "low"
        pack.mkdir(parents=True)
        (pack / "routes.json").write_text(json.dumps({"GET /v1/quote": {"status": 200, "body": {"said": "hi"}}}))
        with (self.r.main / ".harness" / "config.toml").open("a") as f:
            f.write('\n[adapter]\nname = "ios"\n')
        self.r.sh("git", "add", ".harness")
        self.r.sh("git", "commit", "-q", "-m", "ios")
        self.r.sh("git", "push", "-q", "origin", "main")
        self.start()
        (self.r.run_dir / "intent.md").write_text("# ABC-1 intent\n\n## Acceptance\n- A1 [mock:low] shows the quote\n")
        self.assertEqual(self.r.h("ios", "mock", "start", "ABC-1", "low")[0], 0)
        cmd = "curl -fsS http://127.0.0.1:{mock_port}/v1/quote | grep hi"
        code, out = self.r.h("prove", "ABC-1", "A1", "--method", "mock:low", "--cmd", cmd)
        self.assertEqual(code, 0, out)
        self.r.h("ios", "mock", "stop", "ABC-1")
        self.held_elsewhere()
        self.r.sh("git", "-C", str(self.r.root), "push", "-q", "origin", "HEAD")
        self.r.gh_state.write_text(json.dumps({"url": "https://x/1", "state": "OPEN", "isDraft": True, "base": "main",
                                               "head": "harness/abc-1", "body": "## Proof\n- A1 mock — PASS\n"}))
        self.r.force_state(status="claimed-done", pr="https://x/1")
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.record()["proofs"][0]["result"], "PASS")
        # The PR head's own pack is served, so a changed answer shows.
        self.push(".harness/mock/low/routes.json", json.dumps({"GET /v1/quote": {"status": 404}}))
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("A1: the Proof does not hold on the PR head", out)


class ProofMethods(unittest.TestCase):
    def test_every_method_declares_whether_it_replays(self):
        self.assertEqual({m for m, replays in core.REPLAYS.items() if replays}, {"static", "unit", "e2e", "api", "mock"})
        self.assertEqual(core.METHODS, set(core.REPLAYS))

    def test_a_variables_name_is_kept_and_its_value_is_not(self):
        for kept in ('-H "Authorization: Bearer $TOKEN" x', "Authorization: ${TOKEN}", "Bearer $A_1"):
            self.assertEqual(api.redact_auth(kept), kept)
        for text in ("Authorization: Bearer abc", "Authorization: Bearer $abc+def/x", "Bearer pre$TOKEN", "Authorization: Basic abc"):
            self.assertIn("***", api.redact_auth(text), text)


class WhoMayVerify(Claimed):
    def setUp(self):
        super().setUp()
        self.claim()

    def refused(self, words):
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("the run cannot verify itself", out)
        self.assertIn(words, out)
        self.assertIsNone(self.record())
        self.assertEqual(self.state("status"), "claimed-done")

    def test_an_agent_session_is_refused(self):
        self.r.env["CLAUDECODE"] = "1"
        self.refused("CLAUDECODE")

    def test_the_session_that_holds_the_run_is_refused(self):
        with (self.r.run_dir / ".lock").open("a") as f:
            f.write("session: s-1\n")
        self.r.env["HARNESS_SESSION"] = "s-1"
        self.refused("session s-1")
        self.r.env["HARNESS_SESSION"] = "s-2"
        self.assertEqual(self.verify()[0], 0)

    def test_a_child_of_the_holder_is_refused_with_its_environment_hidden(self):
        (self.r.run_dir / ".lock").unlink()
        (self.r.run_dir / ".lock").touch()
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)  # this test process now holds the run
        self.refused("which holds ABC-1")

    def test_a_run_that_has_not_claimed_is_refused(self):
        self.r.force_state(status="work")
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("has not claimed done", out)


class Store(unittest.TestCase):
    HEAD = "a" * 40

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.main = Path(tmp.name) / "repo"
        self.main.mkdir()
        self.keys = {}
        for p in (patch.dict(os.environ, {"HARNESS_HOME": str(Path(tmp.name) / "home")}),
                  patch.object(keychain, "secret", side_effect=lambda service: self.keys.get(service, "")),
                  patch.object(keychain, "store", side_effect=lambda service, value: False)):
            p.start()
            self.addCleanup(p.stop)

    def save(self, result="pass", **values):
        return verification.save(self.main, {"ticket": "A-1", "head": self.HEAD, "result": result, **values})

    def test_a_record_is_found_only_for_its_repo_ticket_and_head(self):
        path = self.save()
        self.assertTrue(verification.passing(self.main, "A-1", self.HEAD))
        self.assertIsNone(verification.load(self.main, "A-1", "b" * 40))
        for ticket, head in (("A-1", "b" * 40), ("A-2", self.HEAD)):
            copy = verification.record_path(self.main, ticket, head)
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_text(path.read_text())
            self.assertIsNone(verification.load(self.main, ticket, head), (ticket, head))

    def test_an_edited_an_unsigned_or_a_broken_record_is_no_record(self):
        path = self.save("fail")
        record = json.loads(path.read_text())
        unsigned = {k: v for k, v in record.items() if k != "mac"}
        for text in (json.dumps({**record, "result": "pass"}), json.dumps(unsigned), "[]", "{", ""):
            path.write_text(text)
            self.assertIsNone(verification.load(self.main, "A-1", self.HEAD), text)

    def test_reading_makes_no_key_and_the_key_file_is_private(self):
        self.assertIsNone(verification.load(self.main, "A-1", self.HEAD))
        self.assertFalse(verification.home().exists())
        self.save()
        self.assertEqual((verification.home() / "key").stat().st_mode & 0o777, 0o600)

    def test_the_key_goes_to_the_keychain_when_there_is_one(self):
        with patch.object(keychain, "store", side_effect=lambda s, v: self.keys.update({s: v}) or True):
            self.save()
        self.assertEqual(list(self.keys), ["harness-verifier"])
        self.assertFalse((verification.home() / "key").exists())
        self.assertTrue(verification.passing(self.main, "A-1", self.HEAD))

    def test_a_path_is_not_a_ticket_or_a_head(self):
        self.assertIsNone(verification.load(self.main, "../A-1", self.HEAD))
        self.assertIsNone(verification.load(self.main, "A-1", "../key"))


class KeychainStore(unittest.TestCase):
    def test_the_value_goes_over_stdin_and_is_read_back(self):
        calls = []

        def run(cmd, **kw):
            calls.append((cmd, kw.get("input", "")))
            return subprocess.CompletedProcess(cmd, 0, "" if "-i" in cmd else "abc\n", "")
        with patch("keychain.subprocess.run", side_effect=run):
            self.assertTrue(keychain.store("svc", "abc"))
        self.assertNotIn("abc", calls[0][0])
        self.assertIn("-w abc", calls[0][1])
        with patch("keychain.subprocess.run", side_effect=FileNotFoundError):
            self.assertFalse(keychain.store("svc", "abc"))


if __name__ == "__main__":
    unittest.main()

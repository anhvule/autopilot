"""The Verifier decides delivery from the PR head and the base, never from the run folder (ADR 0007)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from support import CONFIG, HARNESS, Repo
from test_harness import LifecycleBase

sys.path.insert(0, str(HARNESS.parent))
import keychain  # noqa: E402
import verification  # noqa: E402

AGENT_ENVS = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID", "HARNESS_SESSION", "HARNESS_API_SESSION",
              "CLAUDE_PID")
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
        self.home, fake = base / "home", base / "bin"
        fake.mkdir()
        (fake / "security").write_text("#!/bin/sh\nexit 44\n")  # a Mac's real Keychain is never touched
        (fake / "security").chmod(0o755)
        for name in AGENT_ENVS:
            self.r.env.pop(name, None)
        self.r.env.update(HARNESS_HOME=str(self.home), PATH=f"{fake}{os.pathsep}{self.r.env['PATH']}")
        env = patch.dict(os.environ, {"HARNESS_HOME": str(self.home), "PATH": self.r.env["PATH"]})
        env.start()
        self.addCleanup(env.stop)

    def claim(self):
        self.deliver(self.start())
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.held_elsewhere()
        return out

    def held_elsewhere(self):
        """The run belongs to another live process, as when Autopilot or the owner starts the Verifier."""
        proc = subprocess.Popen(["sleep", "300"])
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        started = subprocess.run(["ps", "-o", "lstart=", "-p", str(proc.pid)], capture_output=True, text=True,
                                 env={**os.environ, "LC_ALL": "C"}).stdout.strip()
        (self.r.run_dir / ".lock").write_text(
            f"pid: {proc.pid}\nstarted: {started}\nsession_pid: {proc.pid}\nsession_started: {started}\n")

    def verify(self):
        return self.r.h("verify", "ABC-1")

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
        self.assertEqual((self.state("status"), self.state("delivered")), ("claimed-done", ""))
        self.assertEqual(self.record()["result"], "fail")
        self.assertIsNone(verification.passing(self.r.main, "ABC-1", head))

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
        self.assertIn("the Verifier starts no server", out)

    def test_a_team_repo_uses_the_main_checkouts_config_and_says_so(self):
        self.r.sh("git", "rm", "-rq", "--cached", ".harness")
        self.r.sh("git", "commit", "-q", "-m", "team repo")
        self.r.sh("git", "push", "-q", "origin", "main")
        with (self.r.main / ".git" / "info" / "exclude").open("a") as f:
            f.write(".harness/\n")
        self.claim()
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertIn("the main checkout", self.record()["config"])


class KnownRed(Claimed):
    files = {"broken": "the base is red\n"}

    def setUp(self):
        super().setUp()
        self.start()
        self.held_elsewhere()
        self.r.sh("git", "-C", str(self.r.root), "push", "-q", "origin", "HEAD")
        self.r.gh_state.write_text(json.dumps({"url": "https://x/1", "state": "OPEN", "isDraft": True,
                                               "head": "harness/abc-1", "base": "main", "body": ""}))
        self.r.force_state(status="claimed-done", pr="https://x/1")

    def test_a_failure_the_base_has_too_is_known_red(self):
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertIn("KNOWN-RED test", out)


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

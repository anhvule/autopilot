"""CI runs the Verifier's model-free part, and the Verifier takes a pass from it only when nothing could have bent it."""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

from support import CONFIG, HARNESS, PLUGIN, Repo, remembered
from test_harness import PASSING_TEST, PR_BODY
from test_verifier import SERVER, Claimed

sys.path.insert(0, str(HARNESS.parent))
import ci_pass  # noqa: E402
import ci_proofs  # noqa: E402
import ci_workflow  # noqa: E402
import core  # noqa: E402
import replay  # noqa: E402

PIN = "acme/harness@" + "c" * 40
WORKFLOW = ci_workflow.PATH
RUN_URL = "https://github.com/acme/repo/actions/runs/7"
SECRET = "hunter2-hunter2"


class WithCI(Claimed):
    """A Solo repo whose base has the workflow. `ci()` runs what the workflow runs, in a clone of its own."""
    config = ""

    def setUp(self):
        super().setUp()
        self.r.env["HARNESS_CI_WAIT"] = "0"
        self.installed(self.config, self.adapter())

    @remembered
    def installed(self, config, adapter):
        r = self.r
        r.sh("git", "config", "remote.origin.url", "https://github.com/acme/repo.git")
        r.sh("git", "config", f"url.{r.origin}.insteadOf", "https://github.com/acme/repo.git")
        if config:
            path = r.main / ".harness" / "config.toml"
            path.write_text(config + path.read_text())
        self.api(**{"repos/acme/harness": "false"})
        code, out = r.h("bootstrap", "--policy", "solo", "--adapter", adapter, "--ci", PIN)
        self.assertEqual(code, 0, out)
        r.sh("git", "add", ".harness", ".github")
        r.sh("git", "commit", "-q", "-m", "harness")
        r.sh("git", "push", "-q", "origin", "main")

    def adapter(self):
        return "api" if 'name = "api"' in self.config else "generic"

    def api(self, **answers):
        """What the fake GitHub answers, by a part of the path."""
        path = self.r.gh_state
        state = json.loads(path.read_text()) if path.exists() else {}
        path.write_text(json.dumps({**state, "api": {**state.get("api", {}), **answers}}))

    def pr(self):
        return json.loads(self.r.gh_state.read_text())

    def ci(self, **event):
        """(exit code, log) of `harness ci` on the PR as it is now."""
        clone = Path(self.r.tmp.name) / "runner" / "repo"
        if clone.exists():
            self.r.sh("rm", "-rf", str(clone.parent))
        clone.parent.mkdir()
        self.r.sh("git", "clone", "-q", str(self.r.origin), str(clone))
        pr = self.pr()
        given = {"head": self.head(), "ref": pr["head"], "base": pr["base"], "body": pr["body"], **event}
        payload = clone.parent / "event.json"
        payload.write_text(json.dumps({
            "repository": {"default_branch": "main"},
            "pull_request": {"head": {"sha": given["head"], "ref": given["ref"]}, "base": {"ref": given["base"]},
                             "body": given["body"]}}))
        env = {k: v for k, v in self.r.env.items() if k != "GREET_TOKEN"}
        env.update(GITHUB_EVENT_PATH=str(payload), HARNESS_HOME=str(clone.parent / "home"))
        p = subprocess.run([sys.executable, str(HARNESS), "ci"], cwd=clone, env=env, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def published(self, log, conclusion="success", **run):
        """GitHub shows this log as the newest run on the PR head."""
        stamped = "".join(f"2026-12-27T07:17:58.3311562Z {line}\n" for line in log.splitlines())
        self.api(**{
            "/pulls?head=": "main\n", "/events": "ready_for_review\n",
            "/runs?head_sha": {"workflow_runs": [{
                "id": 7, "head_sha": self.head(), "head_branch": "harness/abc-1", "event": "pull_request", "path": WORKFLOW,
                "head_repository": {"full_name": "acme/repo"}, "status": "completed", "conclusion": conclusion,
                "html_url": RUN_URL, **run}]},
            "/runs/7/jobs": {"jobs": [{"id": 9, "name": "harness-verify", "conclusion": conclusion,
                                       "runner_group_name": "GitHub Actions"}]},
            "/jobs/9/logs": stamped})

    def passed(self):
        self.claim()
        code, log = self.ci()
        self.assertEqual(code, 0, log)
        self.published(log)
        return log

    def not_counted(self, words, code=0):
        got, out = self.verify()
        self.assertEqual(got, code, out)
        self.assertIn("CI does not count: ", out)
        self.assertIn(words, self.record()["ci"]["why"])
        self.assertTrue(self.record()["checks"][0]["log"], "the check did not run here")
        return out


class InCI(WithCI):
    def test_checks_and_replay_pass_on_the_pr_head(self):
        self.claim()
        code, log = self.ci()
        self.assertEqual(code, 0, log)
        for line in ("PASS test", "PASS A1 [unit]", "PASS A2 [static]", "TESTS 3 on the PR head, 3 on the base"):
            self.assertIn(line, log)
        record = ci_pass.parse(log)
        self.assertEqual((record["head"], record["base"], sorted(record["proofs"])), (self.head(), "main", ["A1", "A2"]))

    def test_a_failed_check_fails(self):
        self.claim()
        self.push("broken")
        code, log = self.ci()
        self.assertEqual(code, 1, log)
        self.assertIn("FAIL test: exit 1", log)
        self.assertNotIn(ci_pass.MARK, log)

    def test_a_failed_replay_fails(self):
        self.claim()
        body = self.pr()["body"]
        self.assertIn("Ran 1 tests", body)
        code, log = self.ci(body=body.replace("Ran 1 tests", "Ran 0 tests"))
        self.assertEqual(code, 1, log)
        self.assertIn("FAIL A1 [unit]: 0 tests ran", log)
        code, log = self.ci(body=body.replace('"README.md:1"', '"gone.md:4"'))
        self.assertEqual(code, 1, log)
        self.assertIn("FAIL A2 [static]", log)

    def test_the_checks_come_from_the_base_and_not_from_the_pr(self):
        self.claim()
        self.push("broken")
        self.push(".harness/config.toml", CONFIG.replace("{test}", json.dumps("python3 -c \"print('Ran 3 tests')\"")))
        self.assertEqual(self.ci()[0], 1)

    def test_nothing_a_command_printed_is_in_the_log(self):
        self.claim()
        leak = f"python3 -c \"import sys; print('Ran 3 tests {SECRET}'); sys.exit(1)\""
        config = self.r.main / ".harness" / "config.toml"
        config.write_text(re.sub(r"(?m)^test = .*$", lambda m: f"test = {json.dumps(leak)}", config.read_text()))
        config.write_text(config.read_text().replace("extra = []", f"extra = [{json.dumps('echo ' + SECRET + '; exit 3')}]"))
        self.r.sh("git", "commit", "-q", "-am", "leaky")
        self.r.sh("git", "push", "-q", "origin", "main")
        body = self.pr()["body"].replace("print('Ran 1 tests')", f"raise SystemExit('{SECRET}')")
        code, log = self.ci(body=body)
        self.assertEqual(code, 1, log)
        self.assertIn("[done] extra 1: exit 3", log)
        self.assertNotIn(SECRET, log)

    def test_a_crash_does_not_print_its_text(self):
        self.claim()
        clone_git = Path(self.r.tmp.name) / "bin"
        clone_git.mkdir()
        real = self.r.sh("which", "git")
        (clone_git / "git").write_text(f"#!/bin/sh\ncase \"$*\" in *'worktree add'*) echo {SECRET} >&2; exit 1;; esac\n"
                                       f"exec {real} \"$@\"\n")
        (clone_git / "git").chmod(0o755)
        self.r.env["PATH"] = f"{clone_git}:{self.r.env['PATH']}"
        code, log = self.ci()
        self.assertEqual(code, 1, log)
        self.assertIn("the checks could not run (Usage)", log)
        self.assertNotIn(SECRET, log)

    def test_what_ci_cannot_check_fails_and_says_nothing_was_checked(self):
        self.claim()
        body = self.pr()["body"]
        for event, words in (({"body": ci_proofs.strip(body)}, "the PR lists no Proofs"),
                             ({"body": body + ci_proofs.block([])}, "cannot be read"),
                             ({"ref": "someone/else"}, "not a harness run's branch"),
                             ({"base": "develop"}, "the PR targets develop, not main"),
                             ({"head": "d" * 40}, "not on a branch of this repo")):
            with self.subTest(words=words):
                code, log = self.ci(**event)
                self.assertEqual(code, 1, log)
                self.assertIn(words, log)

    def test_a_base_without_a_config_fails(self):
        self.claim()
        self.r.sh("git", "rm", "-q", "--cached", ".harness/config.toml")
        self.r.sh("git", "commit", "-q", "-m", "team repo")
        self.r.sh("git", "push", "-q", "origin", "main")
        code, log = self.ci()
        self.assertEqual(code, 1, log)
        self.assertIn("nothing was checked: main has no .harness/config.toml", log)

    def test_outside_actions_it_refuses(self):
        self.r.env.pop("GITHUB_EVENT_PATH", None)
        code, out = self.r.h("ci")
        self.assertEqual(code, 2, out)
        self.assertIn("runs in GitHub Actions", out)


class Accepted(WithCI):
    def test_a_pass_on_the_same_head_replaces_the_checks_and_the_reviewers_still_run(self):
        self.passed()
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertIn(f"its checks and replay count: {RUN_URL}", out)
        record = self.record()
        self.assertEqual((record["result"], record["ci"]["url"]), ("pass", RUN_URL))
        check = record["checks"][0]
        self.assertEqual((check["name"], check["result"], check["tests_ran"], check["log"]), ("test", "PASS", 3, ""))
        self.assertEqual(record["test_count"], {"head": 3, "base": 3})
        self.assertEqual([(row["item"], row["result"], bool(row.get("ci"))) for row in record["proofs"]],
                         [("A1", "PASS", True), ("A2", "PASS", False)])  # what a static Proof read is only known here
        self.assertEqual([row["kind"] for row in record["reviews"]], ["fresh"])
        self.assertTrue(record["reviews"][0]["covered"])
        self.assertEqual(self.state("status"), "delivered")

    def test_a_blocking_finding_still_fails_it(self):
        self.passed()
        self.plan.write_text(json.dumps({"fresh": {"findings": [{
            "id": "F1", "severity": "P1", "origin": "introduced", "file": "greet.py", "line": 1, "summary": "wrong"}]}}))
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("its checks and replay count", out)

    def test_a_static_proof_is_still_compared_with_what_the_run_read(self):
        self.claim()
        self.push("README.md", "other\nSee greet.\n")
        code, log = self.ci()
        self.assertEqual(code, 0, log)
        self.published(log)
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("A2: the Proof does not hold on the PR head: changed since", out)

    def test_a_proof_ci_did_not_see_is_replayed_here(self):
        self.passed()
        path = self.r.run_dir / "verify" / "proofs.jsonl"
        row = [json.loads(line) for line in path.read_text().splitlines()][0]
        for cmd, code in (("python3 -c \"print('Ran 2 tests')\"", 0), ("python3 -m unittest test_nowhere", 1)):
            with path.open("a") as f:
                f.write(json.dumps({**row, "cmd": cmd, "replay": cmd}) + "\n")
            got, out = self.verify()
            self.assertEqual(got, code, out)
            self.assertIn("its checks and replay count", out)
            self.assertNotIn("ci", self.record()["proofs"][0])
        self.assertIn("A1: the Proof does not hold", out)

    def test_a_base_without_the_workflow_says_nothing_about_ci(self):
        self.r.sh("git", "rm", "-q", WORKFLOW)
        self.r.sh("git", "commit", "-q", "-m", "no ci")
        self.r.sh("git", "push", "-q", "origin", "main")
        self.claim()
        self.assertNotIn("harness-proofs", self.pr()["body"])
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertNotIn("CI ", out)
        self.assertEqual(self.record()["ci"], {})


class NotCounted(WithCI):
    """Each way a run could get a green run that shows nothing. The Verifier then checks everything itself."""

    def test_a_workflow_the_pr_changed(self):
        self.passed()
        text = (self.r.root / WORKFLOW).read_text()
        log = self.ci()[1]
        self.push(WORKFLOW, text.replace("harness.py ci", "harness.py ci || true"))
        self.published(log.replace(ci_pass.parse(log)["head"], self.head()))
        self.not_counted(f"{WORKFLOW} on the PR is not the base's")

    def test_a_workflow_from_another_base(self):
        self.passed()
        self.api(**{"/pulls?head=": "main\neasy\n"})
        self.not_counted("harness/abc-1 has a PR onto another branch too")
        self.api(**{"/pulls?head=": "main\n", "/events": "ready_for_review\nbase_ref_changed\n"})
        self.not_counted("the PR's base was changed")

    def test_a_pr_in_another_repo(self):
        self.passed()
        self.gh(url="https://github.com/evil/repo/pull/1")
        self.not_counted("the PR is not in the repo the remote names")

    def test_a_run_that_is_not_this_workflow_on_this_head(self):
        log = self.passed()
        for run in ({"head_sha": "d" * 40}, {"head_branch": "harness/abc-2"}, {"event": "push"},
                    {"path": ".github/workflows/other.yml"}, {"head_repository": {"full_name": "evil/repo"}}):
            with self.subTest(run=run):
                self.published(log, **run)
                self.not_counted("it has no run for this head")

    def test_a_newer_run_that_failed_or_goes_on_hides_an_older_pass(self):
        log = self.passed()
        runs = self.pr()["api"]["/runs?head_sha"]["workflow_runs"]
        for newer, words in (({"conclusion": "failure"}, "it ended with failure"),
                             ({"conclusion": "cancelled"}, "it ended with cancelled"),
                             ({"status": "in_progress", "conclusion": None}, "its run has not ended")):
            with self.subTest(words=words):
                self.published(log)
                self.api(**{"/runs?head_sha": {"workflow_runs": [*runs, {**runs[0], "id": 8, **newer}]}})
                self.not_counted(words)

    def test_a_job_that_ran_elsewhere(self):
        self.passed()
        job = self.pr()["api"]["/runs/7/jobs"]["jobs"][0]
        self.api(**{"/runs/7/jobs": {"jobs": [{**job, "runner_group_name": "Default"}]}})
        self.not_counted("it did not run on a GitHub-hosted runner")
        self.api(**{"/runs/7/jobs": {"jobs": [job, {**job, "name": "extra"}]}})
        self.not_counted("its jobs are not the workflow's")

    def test_a_result_line_that_is_missing_doubled_or_about_something_else(self):
        log = self.passed()
        record = ci_pass.parse(log)
        for bad, words in (("", "no single result line"), (log + ci_pass.line(record), "no single result line"),
                           (ci_pass.line({**record, "head": "d" * 40}), "another PR head"),
                           (ci_pass.line({**record, "fork": "d" * 40}), "another commit where the PR left the base"),
                           (ci_pass.line({**record, "checks": []}), "does not cover the base's checks"),
                           (ci_pass.line({**record, "checks": [["test", "FAIL", 3]]}), "does not cover the base's checks"),
                           (ci_pass.line({"head": 1}), "another PR head")):
            with self.subTest(words=words):
                self.published(bad)
                self.not_counted(words)

    def test_a_base_whose_checks_changed_since(self):
        self.passed()
        config = self.r.main / ".harness" / "config.toml"
        config.write_text(config.read_text().replace("Ran 3 tests", "Ran 4 tests"))
        self.r.sh("git", "commit", "-q", "-am", "new checks")
        self.r.sh("git", "push", "-q", "origin", "main")
        self.not_counted("it was about another .harness/config.toml on the base")

    def test_github_does_not_answer(self):
        self.passed()
        self.gh(api={})
        self.not_counted("GitHub did not answer about pulls")

    def test_red_ci_does_not_fail_a_pr_whose_checks_pass_here(self):
        log = self.passed()
        self.published(log, conclusion="failure")
        self.not_counted("it ended with failure")
        self.assertEqual(self.state("status"), "delivered")

    def test_a_broken_head_fails_here_when_ci_does_not_count(self):
        self.passed()
        self.push("broken")
        self.not_counted("it has no run for this head", code=1)


class SecretCommands(WithCI):
    """An API repo: the command reads a token, so it is not in the PR, and the Verifier replays it itself."""
    config = f'[adapter]\nname = "api"\n\n[api]\nserver = "{sys.executable} serve.py {{port}}"\n'
    files = {"serve.py": SERVER, "said.txt": "hi\n"}

    def test_a_command_with_a_token_stays_out_and_the_verifier_replays_it(self):
        self.r.env["GREET_TOKEN"] = SECRET
        self.start()
        (self.r.run_dir / "intent.md").write_text(
            "# ABC-1 intent\n\n## Acceptance\n- A1 [api] GET / says hi\n- A2 [api] it says hi to anyone\n")
        self.assertEqual(self.r.h("api", "server", "start", "ABC-1")[0], 0)
        self.addCleanup(lambda: self.r.h("api", "server", "stop", "ABC-1"))
        head = self.head()
        self.assertEqual(self.r.h("review", "ABC-1", "record", "--file", self.r.review("fresh", head))[0], 0)
        self.assertEqual(self.r.h("checks", "ABC-1")[0], 0)
        for item, cmd in (("A1", 'curl -fsS -H "Authorization: Bearer $GREET_TOKEN" http://127.0.0.1:{port}/ | grep hi'),
                          ("A2", "curl -fsS http://127.0.0.1:{port}/anyone | grep hi")):
            code, out = self.r.h("prove", "ABC-1", item, "--method", "api", "--cmd", cmd)
            self.assertEqual(code, 0, out)
        body = self.r.run_dir / "pr-body.md"
        body.write_text(PR_BODY.replace("A1 unit", "A1 api").replace("A2 static", "A2 api"))
        code, out = self.r.h("pr", "ABC-1", "--title", "t", "--body-file", str(body))
        self.assertEqual(code, 0, out)
        self.held_elsewhere()
        self.r.force_state(status="claimed-done")
        sent = self.pr()["body"]
        self.assertNotIn("GREET_TOKEN", sent)
        self.assertEqual([row.get("state", "") for row in ci_proofs.read(sent)], ["left-out", ""])
        code, log = self.ci()
        self.assertEqual(code, 0, log)
        self.assertIn("LEFT-OUT A1 [api] (not in the PR, so the Verifier replays it)", log)
        self.assertIn("PASS A2 [api]", log)
        self.published(log)
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertEqual([(row["item"], bool(row.get("ci"))) for row in self.record()["proofs"]], [("A1", False), ("A2", True)])
        self.assertIn("Bearer $GREET_TOKEN", self.record()["proofs"][0]["cmd"])


class ProofBlock(WithCI):
    def kept(self, cmd):
        run = core.Run("ABC-1", self.r.main)
        claims = replay.Claims([{"id": "A1", "method": "unit", "areas": []}],
                               {("A1", False): {"result": "pass", "method": "unit", "cmd": cmd, "replay": cmd}})
        return ci_proofs.rows(run, claims, run.config)[0].get("cmd") == cmd

    def test_the_pr_carries_no_note_output_or_evidence_and_the_body_file_is_left_alone(self):
        self.claim()
        rows = ci_proofs.read(self.pr()["body"])
        self.assertEqual(rows, [{"item": "A1", "method": "unit", "cmd": PASSING_TEST},
                                {"item": "A2", "method": "static", "at": ["README.md:1"]}])
        self.assertNotIn("harness-proofs", (self.r.run_dir / "pr-body.md").read_text())
        # An update replaces the block, also when the run starts from the body on GitHub.
        body = self.r.run_dir / "pr-body.md"
        body.write_text(self.pr()["body"])
        self.assertEqual(self.r.h("pr", "ABC-1", "--title", "t", "--body-file", str(body))[0], 0)
        self.assertEqual(self.pr()["body"].count("harness-proofs"), 1)

    def test_a_command_that_may_hold_a_secret_is_left_out(self):
        (self.r.main / ".env").write_text('PLAIN_NAME="qwertyuiop"\n')
        config = self.r.main / ".harness" / "config.toml"
        config.write_text(config.read_text().replace("copy = []", 'copy = [".env"]'))
        self.assertIn('copy = [".env"]', config.read_text())
        for cmd in ("API_TOKEN=abcd pytest x", "curl -u me:pw http://localhost/", "curl https://me:pw@example.com/",
                    "curl -H 'X-Api-Key: abc' x", "tool --password hello x", "tool --auth-token=abc x", "curl -H 'Cookie: a=b' x",
                    "pytest --key AKIAABCDEFGHIJKLMNOP", "x eyJhbGciOiJIUzI1NiJ9.e30.abc", "x aB3dE5fG7hI9jK1lM3nO5pQ7",
                    "x 0123456789abcdef0123456789abcdef", "curl -H 'Authorization: Basic abc' x", "echo $DB_PASSWORD | x",
                    "pytest -k qwertyuiop", "x ghp_" + "a1" * 18):
            self.assertFalse(self.kept(cmd), cmd)
        for cmd in ("pytest tests/test_auth.py::test_token", "pytest tests/test_token.py -k password_reset", PASSING_TEST,
                    "npx vitest run src/auth/token.test.ts", "curl -fsS http://127.0.0.1:8080/v1/items?limit=3",
                    "xcodebuild test -scheme App -only-testing:AppTests/LoginTests/testSignInWithTwoAccounts",
                    "cd {root} && python3 -m unittest tests.test_session", 'X=1 pytest "$X"'):
            self.assertTrue(self.kept(cmd), cmd)

    def test_no_command_can_end_the_comment(self):
        rows = [{"item": "A1", "method": "unit", "cmd": "echo '--> <b>' && pytest"}]
        text = "## Proof\n- A1\n\n" + ci_proofs.block(rows) + "\n"
        self.assertEqual(text.count("-->"), 1)
        self.assertEqual(ci_proofs.read(text), rows)
        self.assertEqual(ci_proofs.strip(text), "## Proof\n- A1\n\n")
        self.assertEqual(ci_proofs.read(text.replace("\n", "\r\n")), rows)

    def test_a_block_harness_pr_does_not_write_is_refused(self):
        row = {"item": "A1", "method": "unit", "cmd": "x"}
        for rows in ([row, row], [{**row, "item": "x"}], [{**row, "method": "guess"}], [{**row, "cmd": 3}],
                     [{**row, "state": "fine"}], ["A1"], [{"item": "A1"}]):
            with self.assertRaises(core.Fail, msg=str(rows)):
                ci_proofs.read(ci_proofs.block(rows))

    def test_a_body_with_no_room_goes_without_the_block(self):
        self.claim()
        body = self.r.run_dir / "pr-body.md"
        body.write_text(body.read_text() + "x" * 65_000 + "\n")
        code, out = self.r.h("pr", "ABC-1", "--title", "t", "--body-file", str(body))
        self.assertEqual(code, 0, out)
        self.assertIn("no room for the Proofs", out)
        self.assertNotIn("harness-proofs", self.pr()["body"])


class Install(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        self.file = self.r.main / WORKFLOW
        self.private("false")

    def private(self, answer):
        self.r.gh_state.write_text(json.dumps({"api": {"repos/acme/": answer}}))

    def bootstrap(self, *args, policy="solo", adapter="generic"):
        return self.r.h("bootstrap", "--policy", policy, "--adapter", adapter, *args)

    def test_it_is_written_only_when_asked_for(self):
        code, out = self.bootstrap()
        self.assertEqual(code, 0, out)
        self.assertFalse(self.file.exists())
        code, out = self.bootstrap("--ci", PIN)
        self.assertEqual(code, 0, out)
        self.assertIn(f"WROTE {WORKFLOW}", out)
        text = self.file.read_text()
        self.assertNotIn("__", text)
        for part in ("repository: acme/harness  # the harness", "ref: " + "c" * 40, "startsWith(github.head_ref, 'harness/')",
                     "runs-on: ubuntu-latest"):
            self.assertIn(part, text)
        self.assertIn("offer", (PLUGIN / "skills" / "harness-init" / "SKILL.md").read_text().lower())

    def test_it_uses_no_secret_and_may_only_read(self):
        text = (PLUGIN / "templates" / "harness-verify.yml").read_text()
        self.assertNotRegex(text, r"secrets\.|github\.token|GITHUB_TOKEN|pull_request_target|: write")
        self.assertRegex(text, r"(?m)^permissions:\n  contents: read\n\w")
        self.assertEqual(text.count("uses: actions/checkout"), text.count("persist-credentials: false"))
        # What a PR's author writes is never put into a shell line.
        self.assertFalse([line for line in text.splitlines() if "run:" in line and "${{" in line])

    def test_a_team_repo_is_refused_before_anything_is_written(self):
        config = self.r.main / ".harness" / "config.toml"
        self.r.sh("git", "rm", "-q", "--cached", ".harness/config.toml")
        self.r.sh("git", "commit", "-q", "-m", "team")
        self.r.sh("git", "push", "-q", "origin", "main")
        before = config.read_text()
        code, out = self.bootstrap("--ci", PIN, policy="team")
        self.assertEqual(code, 1, out)
        self.assertIn("is not committed on main", out)
        self.assertEqual((config.read_text(), self.file.exists()), (before, False))

    def test_a_simulator_check_a_private_harness_and_a_bad_pin_are_refused(self):
        code, out = self.bootstrap("--ci", PIN, "--set", "commands.test=xcodebuild test -destination id={sim}", adapter="ios")
        self.assertEqual(code, 1, out)
        self.assertIn("test needs {sim}", out)
        self.assertEqual(self.bootstrap("--ci", "acme/harness@main")[0], 2)
        self.private("true")
        code, out = self.bootstrap("--ci", PIN)
        self.assertEqual(code, 1, out)
        self.assertIn("is private", out)
        self.assertFalse(self.file.exists())

    def test_a_second_time_only_the_pin_changes(self):
        self.assertEqual(self.bootstrap("--ci", PIN)[0], 0)
        mine = self.file.read_text().replace("      # Add the steps", "      - uses: actions/setup-node@v6\n      # Add the steps")
        self.file.write_text(mine)
        code, out = self.bootstrap("--ci", "acme/fork@" + "e" * 40)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.file.read_text(), mine.replace("acme/harness", "acme/fork").replace("c" * 40, "e" * 40))

    def test_the_pin_is_this_harness_when_ci_can_fetch_it(self):
        self.r.env["HARNESS_PLUGIN_ROOT"] = str(self.r.main)  # stands in for the plugin's checkout
        self.r.sh("git", "config", "remote.origin.url", "git@github.com:acme/plugin.git")
        code, out = self.bootstrap("--ci")
        self.assertEqual(code, 0, out)
        self.assertIn(f"ref: {self.r.sh('git', 'rev-parse', 'HEAD')}", self.file.read_text())
        self.r.sh("git", "commit", "-q", "--allow-empty", "-m", "local")
        self.assertIn("which is not pushed", self.bootstrap("--ci")[1])
        self.r.env["HARNESS_PLUGIN_ROOT"] = str(self.r.origin)
        self.assertIn("is not a git checkout", self.bootstrap("--ci")[1])

    def test_a_remotes_url_gives_the_repo(self):
        for url in ("https://github.com/a/b.git", "https://x@github.com/a/b", "git@github.com:a/b.git", "ssh://git@github.com/a/b.git"):
            self.assertEqual(ci_workflow.slug(url), ("github.com", "a/b"), url)
        for url in ("/tmp/origin.git", "", "https://github.com/a", "file:///a/b"):
            self.assertEqual(ci_workflow.slug(url), ("", ""), url)


if __name__ == "__main__":
    unittest.main()

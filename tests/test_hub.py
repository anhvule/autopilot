import json
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path

from support import PLUGIN, Repo

HUB = PLUGIN / "skills" / "hub" / "scripts" / "hub.py"


class HubCase(unittest.TestCase):
    def setUp(self):
        self.product = Repo()
        self.addCleanup(self.product.close)
        self.hub = Path(self.product.tmp.name).resolve() / "hub"
        self.assertEqual(self.hb("init", str(self.hub), cwd=self.product.tmp.name)[0], 0)

    def hb(self, *args, cwd=None):
        p = subprocess.run([sys.executable, str(HUB), *args], cwd=cwd or self.hub, env=self.product.env,
                           capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def add_product(self):
        code, out = self.hb("repo", "add", "app", "--path", str(self.product.main), "--role", "the client app")
        self.assertEqual(code, 0, out)
        return out

    def registry(self):
        return tomllib.loads((self.hub / "hub.toml").read_text())


class Registry(HubCase):
    def test_init_and_repo_add_link_the_harness(self):
        self.assertTrue((self.hub / "CLAUDE.md").exists())
        self.assertIn("tasks/", (self.hub / ".gitignore").read_text())
        out = self.add_product()
        self.assertIn("LINKED app", out)
        row = self.registry()["repos"]["app"]
        self.assertEqual((row["base"], row["mode"], row["guides"]), ("main", "build", ["README.md"]))
        settings = json.loads((self.hub / ".claude" / "settings.json").read_text())
        self.assertIn(str(self.product.main), settings["permissions"]["additionalDirectories"])
        deny = settings["permissions"]["deny"]
        self.assertIn("Read(.env)", deny)
        self.assertIn("Read(**/.env)", deny)
        self.assertIn("Edit(**/*.keystore)", deny)
        self.assertIn("Bash(cat *.env*)", deny)
        self.assertIn("Bash(source *id_rsa*)", deny)
        self.assertFalse(any(rule.startswith("Grep(") for rule in deny))
        self.assertEqual(deny.count("Read(**/.env)"), 1)
        cfg = tomllib.loads((self.product.main / ".harness" / "config.toml").read_text())
        self.assertEqual(cfg["hub"]["tasks_dir"], str(self.hub / "tasks"))
        local = json.loads((self.product.main / ".claude" / "settings.local.json").read_text())
        self.assertIn(str(self.hub / "tasks"), local["permissions"]["additionalDirectories"])

    def test_reinit_refreshes_secret_deny_rules(self):
        settings_path = self.hub / ".claude" / "settings.json"
        data = json.loads(settings_path.read_text())
        data["permissions"]["deny"] = ["Read(**/.env)", "Bash(curl *)", "Read(obsolete.secret)"]
        settings_path.write_text(json.dumps(data, indent=2) + "\n")
        manifest = self.hub / ".harness" / "secret-deny.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps({"rules": ["Read(**/.env)", "Read(obsolete.secret)"]}, indent=2) + "\n")
        code, out = self.hb("init", str(self.hub))
        self.assertEqual(code, 0, out)
        self.assertIn("EXISTS", out)
        deny = json.loads(settings_path.read_text())["permissions"]["deny"]
        self.assertIn("Bash(curl *)", deny)
        self.assertIn("Edit(.env)", deny)
        self.assertIn("Bash(cat *.env*)", deny)
        self.assertNotIn("Read(obsolete.secret)", deny)
        self.assertEqual(deny.count("Read(**/.env)"), 1)
        dirs = json.loads(settings_path.read_text())["permissions"]["additionalDirectories"]
        self.assertEqual(dirs, [])

    def test_repo_add_needs_a_role_and_a_checkout(self):
        self.assertEqual(self.hb("repo", "add", "app", "--path", str(self.product.main))[0], 2)
        self.assertEqual(self.hb("repo", "add", "app", "--path", "/tmp", "--role", "x")[0], 2)


class Tasks(HubCase):
    def test_find_resumes_by_ticket_and_asks_when_unsure(self):
        self.assertIn("NEW", self.hb("find", "why", "do", "quotes", "expire")[1])
        self.assertEqual(self.hb("new", "quote-expiry", "--kind", "investigate", "why do quotes expire early? ABC-7")[0], 0)
        self.assertEqual(self.hb("new", "quote-fees", "--kind", "answer", "what fee do quotes show")[0], 0)
        self.assertIn("RESUME quote-expiry", self.hb("find", "follow up on ABC-7")[1])
        self.assertIn("ASK", self.hb("find", "quote", "question")[1])

    def test_slug_rules(self):
        code, out = self.hb("new", "abc-12-fix", "--kind", "answer", "x")
        self.assertEqual(code, 2, out)
        self.assertFalse((self.hub / "tasks" / "abc-12-fix").exists(), out)
        code, out = self.hb("new", "one-two-three-four-five", "--kind", "answer", "x")
        self.assertEqual(code, 2, out)
        self.assertFalse((self.hub / "tasks" / "one-two-three-four-five").exists(), out)

    def test_refused_new_leaves_no_task_folder(self):
        code, out = self.hb("new", "ok-slug", "--kind", "answer")  # no ask
        self.assertEqual(code, 2, out)
        self.assertFalse((self.hub / "tasks" / "ok-slug").exists(), out)
        blank = self.hub / "blank.md"
        blank.write_text("   \n")
        code, out = self.hb("new", "blank-ask", "--kind", "answer", "--ask-file", str(blank))
        self.assertEqual(code, 2, out)
        self.assertFalse((self.hub / "tasks" / "blank-ask").exists(), out)

    def test_ask_file_with_trailing_words_is_refused(self):
        ask = self.hub / "ask.md"
        ask.write_text("the ask\n")
        code, out = self.hb("new", "from-file", "--kind", "answer", "--ask-file", str(ask), "extra words")
        self.assertEqual(code, 2, out)
        self.assertNotIn("unrecognized arguments", out)
        self.assertIn("not both", out)
        self.assertFalse((self.hub / "tasks" / "from-file").exists(), out)
        # The command refuses before it reads the file, so a missing file is the same error.
        code, out = self.hb("new", "missing-file", "--kind", "answer", "--ask-file",
                            str(self.hub / "no-such-ask.md"), "extra words")
        self.assertEqual(code, 2, out)
        self.assertNotIn("unrecognized arguments", out)
        self.assertNotIn("Traceback", out)
        self.assertFalse((self.hub / "tasks" / "missing-file").exists(), out)
        # Words before the options land in `ask` on every Python; still the command's refusal.
        code, out = self.hb("new", "words-first", "extra", "words", "--kind", "answer", "--ask-file", str(ask))
        self.assertEqual(code, 2, out)
        self.assertIn("not both", out)
        self.assertFalse((self.hub / "tasks" / "words-first").exists(), out)

    def test_missing_ask_file_is_a_usage_error(self):
        code, out = self.hb("new", "missing-only", "--kind", "answer", "--ask-file", str(self.hub / "no-such.md"))
        self.assertEqual(code, 2, out)
        self.assertNotIn("Traceback", out)
        self.assertIn("ask-file", out)
        self.assertFalse((self.hub / "tasks" / "missing-only").exists(), out)

    def test_existing_task_says_resume_even_when_the_new_ask_is_bad(self):
        self.assertEqual(self.hb("new", "fees", "--kind", "answer", "fees?")[0], 0)
        code, out = self.hb("new", "fees", "--kind", "answer")
        self.assertEqual(code, 2, out)
        self.assertIn("resume", out)
        code, out = self.hb("new", "fees", "--kind", "answer", "--ask-file", str(self.hub / "no-such.md"))
        self.assertEqual(code, 2, out)
        self.assertIn("resume", out)
        self.assertNotIn("Traceback", out)

    def test_ask_file_alone_or_words_alone_create_the_task(self):
        code, out = self.hb("new", "from-words", "--kind", "answer", "why do quotes expire")
        self.assertEqual(code, 0, out)
        self.assertIn("why do quotes expire", (self.hub / "tasks" / "from-words" / "inputs.md").read_text())
        ask = self.hub / "ask.md"
        ask.write_text("the ask from the file\n")
        code, out = self.hb("new", "from-file", "--kind", "answer", "--ask-file", str(ask))
        self.assertEqual(code, 0, out)
        self.assertIn("the ask from the file", (self.hub / "tasks" / "from-file" / "inputs.md").read_text())
        self.assertNotIn("extra", (self.hub / "tasks" / "from-file" / "inputs.md").read_text())

    def test_decisions_are_numbered_and_sourced(self):
        self.hb("new", "fees", "--kind", "answer", "fees?")
        self.assertEqual(self.hb("decision", "fees", "Round fees to 2 decimals")[0], 1)
        self.assertIn("DECISION #1", self.hb("decision", "fees", "Round to 2", "--source", "owner 2026-11-03")[1])
        self.assertIn("DECISION #2", self.hb("decision", "fees", "Show unit", "--source", "web:src/fee.ts:4@abc1234")[1])


class Pull(HubCase):
    def setUp(self):
        super().setUp()
        self.api = Repo()
        self.addCleanup(self.api.close)
        self.hb("repo", "add", "api", "--path", str(self.api.main), "--role", "backend", "--investigate-only")
        self.hb("new", "why-slow", "--kind", "investigate", "why is the quote slow")

    def test_clean_checkout_pulls_and_records_sha(self):
        code, out = self.hb("pull", "api", "--slug", "why-slow")
        self.assertEqual(code, 0, out)
        sha = self.api.sh("git", "rev-parse", "HEAD")[:12]
        self.assertIn(f"PULLED api@{sha}", out)
        self.assertIn(f"api@{sha}", self.hb("state", "why-slow")[1])

    def test_other_branch_or_dirt_is_left_alone_and_read_at_sha(self):
        self.api.sh("git", "checkout", "-q", "-b", "wip")
        (self.api.main / "README.md").write_text("local edit\n")
        code, out = self.hb("pull", "api", "--slug", "why-slow")
        self.assertEqual(code, 0, out)
        self.assertIn("NOT PULLED api", out)
        self.assertIn("READ AT api@", out)
        self.assertEqual(self.api.sh("git", "branch", "--show-current"), "wip")
        self.assertEqual((self.api.main / "README.md").read_text(), "local edit\n")

    def test_check_requires_box_and_citations_at_pulled_sha(self):
        self.hb("pull", "api", "--slug", "why-slow")
        sha = self.api.sh("git", "rev-parse", "HEAD")[:12]
        findings = self.hub / "tasks" / "why-slow" / "findings.md"
        findings.write_text("Quotes call the DB twice.\n")
        self.assertIn("Read this", self.hb("check", "why-slow")[1])
        box = "**Read this**\nWhat: two DB calls per quote\nNeeds you: Nothing needs you — findings are final.\n\n"
        findings.write_text(box + f"See api:README.md:1@{sha}.\n")
        code, out = self.hb("check", "why-slow")
        self.assertEqual(code, 0, out)
        self.assertIn("status: REPORTED", self.hb("state", "why-slow")[1])
        findings.write_text(box + "See api:README.md:1@deadbeef12.\n")
        self.assertIn("but the task read", self.hb("check", "why-slow")[1])
        findings.write_text(box + "See web:x.ts:1@abcdef1.\n")
        self.assertIn("unknown repo 'web'", self.hb("check", "why-slow")[1])
        findings.write_text("**Read this**\nWhat: x\nNeeds you: please confirm my recommendation\n\n"
                            f"api:README.md:1@{sha}\n")
        self.assertIn("never a Needs-you item", self.hb("check", "why-slow")[1])


class ClarifyRoundTrip(HubCase):
    def test_build_parks_hub_answers_build_resumes(self):
        self.add_product()
        p = self.product
        self.hb("new", "new-checkout", "--kind", "investigate", "spec the new checkout")
        self.assertEqual(p.h("init", "ABC-1", "--hub", "new-checkout", "--unattended")[0], 0)
        code, out = p.h("clarify", "ABC-1", "ask", "--blocking", "--context", "fee unit?", "--options", "A cents / B dollars")
        self.assertEqual(code, 3, out)
        clar = self.hub / "tasks" / "new-checkout" / "clarify" / "ABC-1.md"
        self.assertTrue(clar.exists())
        out = self.hb("clarify", "list")[1]
        self.assertIn("new-checkout ABC-1 Q1 OPEN blocking=true", out)
        self.assertEqual(self.hb("clarify", "answer", "new-checkout", "ABC-1", "Q1", "--answer", "B")[0], 1)
        self.assertIn("never settles", self.hb("clarify", "answer", "new-checkout", "ABC-1", "Q1", "--answer", "B",
                                               "--source", "findings says likely dollars")[1])
        self.assertEqual(p.h("clarify", "ABC-1", "status")[0], 3)
        code, out = self.hb("clarify", "answer", "new-checkout", "ABC-1", "Q1", "--answer", "B dollars",
                            "--source", "DECISIONS #3", "--cause", "spec-said")
        self.assertEqual(code, 0, out)
        self.assertEqual(p.h("clarify", "ABC-1", "status")[0], 0)
        text = clar.read_text()
        self.assertIn("answer: B dollars", text)
        self.assertIn("answered_by: hub", text)
        self.assertIn("0 open", self.hb("clarify", "list")[1])

    def test_unsettled_questions_go_to_the_owner(self):
        self.add_product()
        p = self.product
        self.hb("new", "new-checkout", "--kind", "investigate", "spec")
        p.h("init", "ABC-1", "--hub", "new-checkout")
        p.h("clarify", "ABC-1", "ask", "--blocking", "--context", "refund on expiry?", "--options", "A yes / B no")
        self.assertEqual(self.hb("clarify", "needs-owner", "new-checkout", "ABC-1", "Q1")[0], 0)
        self.assertIn("1 need the owner", self.hb("clarify", "list")[1])
        self.assertEqual(p.h("clarify", "ABC-1", "status")[0], 3)


if __name__ == "__main__":
    unittest.main()

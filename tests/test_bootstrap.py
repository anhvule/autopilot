import json
import sys
import tomllib
import unittest
from pathlib import Path

from support import PLUGIN, Repo

sys.path.insert(0, str(PLUGIN / "skills" / "build" / "scripts"))
import harness  # noqa: E402

# The read verbs the settings rules name. Bash `*` matches any text, including spaces.
READ_VERBS = (
    "cat", "less", "head", "tail", "grep", "rg", "sed", "awk",
    "cp", "mv", "echo", "tee", "xxd", "strings", "source",
)


def bash_rule(verb, pattern):
    body = pattern if pattern.startswith("*") else f"*{pattern}"
    if not body.endswith("*"):
        body += "*"
    return f"Bash({verb} {body})"


def expected_deny(patterns):
    rules = []
    for pattern in patterns:
        rules += [f"Read({pattern})", f"Read(**/{pattern})", f"Edit({pattern})", f"Edit(**/{pattern})"]
        rules += [bash_rule(verb, pattern) for verb in READ_VERBS]
    return rules


class Bootstrap(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    def config(self):
        return tomllib.loads((self.r.main / ".harness" / "config.toml").read_text())

    def exclude(self):
        return (self.r.main / ".git" / "info" / "exclude").read_text().splitlines()

    def test_inspect_reports_facts_as_json(self):
        code, out = self.r.h("inspect")
        self.assertEqual(code, 0, out)
        facts = json.loads(out)
        self.assertEqual(facts["base"], "main")
        self.assertEqual(facts["authors"], 1)
        self.assertTrue(facts["has_config"])

    def test_team_repo_keeps_harness_local_and_doctor_passes(self):
        r = self.r
        code, out = r.h("bootstrap", "--policy", "team", "--money", "yes", "--set", "lane.custom=kept")
        self.assertEqual(code, 0, out)
        self.assertIn(".harness/", self.exclude())
        self.assertIn("task/", self.exclude())
        deny = json.loads((r.main / ".claude" / "settings.local.json").read_text())["permissions"]["deny"]
        self.assertIn("Read(**/.env)", deny)
        self.assertFalse((r.main / ".claude" / "settings.json").exists())
        self.assertTrue(self.config()["app"]["moves_value"])
        # re-run merges: earlier values and the review checks survive
        r.h("bootstrap", "--policy", "team")
        self.assertEqual(self.config()["lane"]["custom"], "kept")
        self.assertIn("RC-1", (r.main / ".harness" / "review-checks.md").read_text())
        code, out = r.h("doctor", "--full")
        self.assertEqual(code, 0, out)
        self.assertIn("DOCTOR OK", out)

    def test_solo_repo_writes_tracked_settings(self):
        self.r.h("bootstrap", "--policy", "solo")
        self.assertTrue((self.r.main / ".claude" / "settings.json").exists())
        self.assertNotIn(".harness/", self.exclude())

    def test_doctor_flags_missing_tools_and_red_base(self):
        r = self.r
        r.h("bootstrap", "--policy", "solo", "--set", "commands.test=nosuchtool-xyz --run")
        code, out = r.h("doctor", "--full")
        self.assertEqual(code, 1)
        self.assertIn("`nosuchtool-xyz` not on PATH", out)
        self.assertIn("test command failed on base", out)

    def test_doctor_before_bootstrap_fails_on_config(self):
        (self.r.main / ".harness" / "config.toml").unlink()
        code, out = self.r.h("doctor")
        self.assertEqual(code, 1)
        self.assertIn("no .harness/config.toml", out)

    def deny(self, policy):
        name = "settings.local.json" if policy == "team" else "settings.json"
        path = self.r.main / ".claude" / name
        return json.loads(path.read_text())["permissions"]["deny"], path

    def test_one_secret_list_writes_read_edit_and_bash_rules(self):
        # Grep(path) is accepted by Claude Code and never matched; Read covers Grep.
        for policy, other in (("team", "settings.json"), ("solo", "settings.local.json")):
            r = Repo()
            self.addCleanup(r.close)
            path = r.main / ".harness" / "config.toml"
            path.write_text(path.read_text() + '\n[secrets]\npatterns = ["credentials.json", ".env", "*.pem*"]\n')
            code, out = r.h("bootstrap", "--policy", policy)
            self.assertEqual(code, 0, out)
            name = "settings.local.json" if policy == "team" else "settings.json"
            deny = json.loads((r.main / ".claude" / name).read_text())["permissions"]["deny"]
            self.assertFalse((r.main / ".claude" / other).exists(), policy)
            patterns = list(dict.fromkeys([*harness.SECRET_GLOBS, "credentials.json"]))
            for rule in expected_deny(patterns):
                self.assertIn(rule, deny, policy)
            self.assertEqual(deny.count("Read(.env)"), 1, policy)
            self.assertIn("Bash(cat *.env.*)", deny, policy)
            self.assertIn("Bash(source *id_rsa*)", deny, policy)
            self.assertIn("Read(*.pem*)", deny, policy)
            self.assertEqual(deny.count("Bash(cat *.pem*)"), 1, policy)
            self.assertFalse(any(rule.startswith("Grep(") for rule in deny), policy)

    def test_rebootstrap_keeps_owner_rules_and_replaces_generated_ones(self):
        r = self.r
        cfg = r.main / ".harness" / "config.toml"
        cfg.write_text(cfg.read_text() + '\n[secrets]\npatterns = ["credentials.json"]\n')
        code, out = r.h("bootstrap", "--policy", "solo")
        self.assertEqual(code, 0, out)
        deny, path = self.deny("solo")
        self.assertIn("Read(credentials.json)", deny)
        data = json.loads(path.read_text())
        data["permissions"]["deny"] = [rule for rule in deny if rule != "Edit(.env)"]
        data["permissions"]["deny"].append("Bash(curl *)")
        path.write_text(json.dumps(data, indent=2) + "\n")
        text = cfg.read_text().replace('patterns = ["credentials.json"]', "patterns = []")
        cfg.write_text(text)
        code, out = r.h("bootstrap", "--policy", "solo")
        self.assertEqual(code, 0, out)
        deny, _ = self.deny("solo")
        self.assertIn("Bash(curl *)", deny)
        self.assertIn("Edit(.env)", deny)
        self.assertIn("Bash(cat *.env*)", deny)
        self.assertNotIn("Read(credentials.json)", deny)
        self.assertNotIn("Bash(cat *credentials.json*)", deny)
        self.assertIn("Bash(cat *.env.*)", deny)
        self.assertEqual(deny.count("Read(.env)"), 1)
        self.assertEqual(deny.count("Bash(curl *)"), 1)

    def test_doctor_fails_when_a_generated_deny_rule_is_missing(self):
        r = self.r
        code, out = r.h("bootstrap", "--policy", "team")
        self.assertEqual(code, 0, out)
        code, out = r.h("doctor")
        self.assertEqual(code, 0, out)
        self.assertIn("DOCTOR OK", out)
        deny, path = self.deny("team")
        self.assertIn("Bash(source *.env*)", deny)
        data = json.loads(path.read_text())
        data["permissions"]["deny"] = [rule for rule in deny if rule != "Bash(source *.env*)"]
        path.write_text(json.dumps(data, indent=2) + "\n")
        code, out = r.h("doctor")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL secret deny rules", out)
        self.assertIn("secret deny rule(s) missing", out)
        self.assertIn("Bash(source *.env*)", out)
        code, out = r.h("bootstrap", "--policy", "team")
        self.assertEqual(code, 0, out)
        code, out = r.h("doctor")
        self.assertEqual(code, 0, out)
        self.assertIn("DOCTOR OK", out)

    def test_bootstrap_refuses_a_broken_deny_manifest(self):
        r = self.r
        code, out = r.h("bootstrap", "--policy", "solo")
        self.assertEqual(code, 0, out)
        manifest = r.main / ".harness" / "secret-deny.json"
        manifest.write_text("{")
        before = (r.main / ".claude" / "settings.json").read_text()
        code, out = r.h("bootstrap", "--policy", "solo")
        self.assertEqual(code, 1, out)
        self.assertIn("secret-deny.json", out)
        self.assertEqual((r.main / ".claude" / "settings.json").read_text(), before)


class WorktreePrep(unittest.TestCase):
    def test_init_copies_untracked_files_and_runs_setup(self):
        r = Repo()
        self.addCleanup(r.close)
        (r.main / ".env").write_text("KEY=dev-value\n")
        r.h("bootstrap", "--policy", "solo", "--copy", ".env", "--set", "commands.setup=touch setup-ran")
        code, out = r.h("init", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("COPIED .env", out)
        self.assertIn("SETUP ok", out)
        self.assertEqual((r.root / ".env").read_text(), "KEY=dev-value\n")
        self.assertTrue((r.root / "setup-ran").exists())


class Backup(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        self.r.h("bootstrap", "--policy", "team")
        self.dest = str(Path(self.r.tmp.name) / "backups")

    def test_backup_hash_skips_and_restore_is_a_dry_run(self):
        r = self.r
        code, out = r.h("backup", "--dest", self.dest)
        self.assertEqual(code, 0, out)
        self.assertIn("BACKED UP", out)
        self.assertIn("SKIP unchanged", r.h("backup", "--dest", self.dest)[1])
        (r.main / ".harness" / "review-checks.md").write_text("changed\n")
        code, out = r.h("restore", "--dest", self.dest)
        self.assertEqual(code, 0, out)
        self.assertIn("overwrite", out)
        self.assertIn("DRY RUN", out)
        self.assertEqual((r.main / ".harness" / "review-checks.md").read_text(), "changed\n")

    def test_backup_refuses_secret_values(self):
        r = self.r
        (r.main / ".harness" / "notes.md").write_text("API_TOKEN = abcdefghijklmnopqrstuvwxyz0123\n")
        code, out = r.h("backup", "--dest", self.dest)
        self.assertEqual(code, 1)
        self.assertIn("secret-named value", out)
        (r.main / ".harness" / "notes.md").write_text("-----BEGIN RSA PRIVATE KEY-----\n")
        self.assertIn("PEM private key", r.h("backup", "--dest", self.dest)[1])

    def test_backup_refuses_secret_files(self):
        (self.r.main / ".harness" / "deploy.pem").write_text("x")
        code, out = self.r.h("backup", "--dest", self.dest)
        self.assertEqual(code, 1)
        self.assertIn("deploy.pem", out)


if __name__ == "__main__":
    unittest.main()

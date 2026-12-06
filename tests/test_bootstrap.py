import fnmatch
import json
import re
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path

from support import PLUGIN, Repo

HUB = PLUGIN / "skills" / "hub" / "scripts" / "hub.py"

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

    def test_repeated_set_flags_all_reach_the_written_config(self):
        code, out = self.r.h(
            "bootstrap", "--policy", "solo",
            "--set", "commands.typecheck=echo type",
            "--set", "commands.lint=echo lint",
            "--set", "commands.test=echo test",
        )
        self.assertEqual(code, 0, out)
        commands = self.config()["commands"]
        self.assertEqual(commands["typecheck"], "echo type")
        self.assertEqual(commands["lint"], "echo lint")
        self.assertEqual(commands["test"], "echo test")

    def test_one_set_flag_with_several_values_still_reaches_the_config(self):
        code, out = self.r.h(
            "bootstrap", "--policy", "solo",
            "--set", "commands.typecheck=echo type", "commands.lint=echo lint", "commands.test=echo test",
        )
        self.assertEqual(code, 0, out)
        commands = self.config()["commands"]
        self.assertEqual(commands["typecheck"], "echo type")
        self.assertEqual(commands["lint"], "echo lint")
        self.assertEqual(commands["test"], "echo test")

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

    def test_bash_deny_rules_let_ios_type_name_a_secret_file(self):
        # Verb rules match the whole command. `cat .env` is denied. The type
        # command names the same file and matches none of them.
        r = self.r
        code, out = r.h("bootstrap", "--policy", "solo")
        self.assertEqual(code, 0, out)
        deny, _ = self.deny("solo")
        patterns = [rule[len("Bash("):-1] for rule in deny if rule.startswith("Bash(") and rule.endswith(")")]
        type_cmd = "python3 harness.py ios type ABC-1 --text-env SEED --env-file .env"
        self.assertTrue(any(fnmatch.fnmatch("cat .env", pattern) for pattern in patterns), patterns)
        hit = next((pattern for pattern in patterns if fnmatch.fnmatch(type_cmd, pattern)), None)
        self.assertIsNone(hit, hit)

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

    def test_backup_does_not_copy_the_simulator_pin(self):
        r = self.r
        pin = r.main / ".harness" / "simulator-pin.json"
        pin.write_text('{"device": "t.iPhone-16", "runtime": "com.apple.CoreSimulator.SimRuntime.iOS-18-0"}\n')
        code, out = r.h("backup", "--dest", self.dest)
        self.assertEqual(code, 0, out)
        snaps = sorted(p for p in Path(self.dest).glob("*") if (p / "MANIFEST.sha256").is_file())
        self.assertEqual(len(snaps), 1, out)
        manifest = (snaps[0] / "MANIFEST.sha256").read_text()
        self.assertNotIn("simulator-pin.json", manifest)
        self.assertFalse((snaps[0] / ".harness" / "simulator-pin.json").exists())
        self.assertTrue((snaps[0] / ".harness" / "config.toml").is_file())


class HubBackup(unittest.TestCase):
    """When [hub] tasks_dir is set, snapshots live in the hub and are committed."""

    def setUp(self):
        self.product = Repo()
        self.addCleanup(self.product.close)
        self.home = Path(self.product.tmp.name) / "home"
        self.home.mkdir()
        self.product.env["HOME"] = str(self.home)
        self.hub = Path(self.product.tmp.name).resolve() / "hub"
        code, out = self.hb("init", str(self.hub), cwd=self.product.tmp.name)
        self.assertEqual(code, 0, out)
        code, out = self.product.h("bootstrap", "--policy", "team")
        self.assertEqual(code, 0, out)
        code, out = self.hb("repo", "add", "app", "--path", str(self.product.main), "--role", "the client app")
        self.assertEqual(code, 0, out)
        self.assertIn("LINKED app", out)

    def hb(self, *args, cwd=None):
        p = subprocess.run([sys.executable, str(HUB), *args], cwd=cwd or self.hub, env=self.product.env,
                           capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def git(self, repo, *args):
        p = subprocess.run(["git", "-C", str(repo), *args], env=self.product.env,
                           capture_output=True, text=True)
        return p.returncode, (p.stdout + p.stderr).strip()

    def snaps(self):
        dest = self.hub / "backups" / self.product.main.name
        if not dest.exists():
            return []
        return sorted(p for p in dest.iterdir() if (p / "MANIFEST.sha256").is_file())

    def commits(self):
        code, out = self.git(self.hub, "rev-list", "--count", "HEAD")
        return int(out) if code == 0 else 0

    def test_backup_commits_a_dated_snapshot_the_hub_does_not_ignore(self):
        code, out = self.product.h("backup")
        self.assertEqual(code, 0, out)
        snaps = self.snaps()
        self.assertEqual(len(snaps), 1, out)
        self.assertRegex(snaps[0].name, r"^\d{4}-\d{2}-\d{2}-\d{6}$")
        self.assertTrue((snaps[0] / ".harness" / "config.toml").is_file())
        self.assertIn(str(snaps[0]), out)
        self.assertIn("NOT PUSHED", out)
        self.assertEqual(self.commits(), 1, out)
        code, ignored = self.git(self.hub, "check-ignore", "-q", "--", "backups")
        self.assertNotEqual(code, 0, ignored)
        code, files = self.git(self.hub, "ls-files")
        self.assertEqual(code, 0, files)
        self.assertIn("MANIFEST.sha256", files)
        self.assertTrue(files.splitlines()[0].startswith("backups/"))

    def test_a_bare_remote_receives_the_commit(self):
        bare = Path(self.product.tmp.name) / "hub.git"
        self.assertEqual(subprocess.run(
            ["git", "init", "-q", "--bare", "-b", "main", str(bare)], env=self.product.env).returncode, 0)
        self.assertEqual(self.git(self.hub, "remote", "add", "origin", str(bare))[0], 0)
        code, out = self.product.h("backup")
        self.assertEqual(code, 0, out)
        self.assertIn("PUSHED origin", out)
        _, branch = self.git(self.hub, "branch", "--show-current")
        code, files = self.git(bare, "ls-tree", "-r", "--name-only", branch)
        self.assertEqual(code, 0, files)
        self.assertIn("MANIFEST.sha256", files)
        self.assertTrue(any(line.startswith("backups/") for line in files.splitlines()))

    def test_backup_commit_leaves_other_staged_hub_files_staged(self):
        stray = self.hub / "notes.txt"
        stray.write_text("wip\n")
        self.assertEqual(self.git(self.hub, "add", "notes.txt")[0], 0)
        code, out = self.product.h("backup")
        self.assertEqual(code, 0, out)
        _, committed = self.git(self.hub, "show", "--name-only", "--pretty=format:", "HEAD")
        self.assertNotIn("notes.txt", committed.splitlines())
        self.assertTrue(any(line.startswith("backups/") for line in committed.splitlines()), committed)
        _, staged = self.git(self.hub, "diff", "--cached", "--name-only")
        self.assertIn("notes.txt", staged.splitlines())

    def test_a_remote_added_later_receives_the_snapshot_without_a_new_commit(self):
        code, out = self.product.h("backup")
        self.assertEqual(code, 0, out)
        self.assertEqual((len(self.snaps()), self.commits()), (1, 1), out)
        bare = Path(self.product.tmp.name) / "hub.git"
        self.assertEqual(subprocess.run(
            ["git", "init", "-q", "--bare", "-b", "main", str(bare)], env=self.product.env).returncode, 0)
        self.assertEqual(self.git(self.hub, "remote", "add", "origin", str(bare))[0], 0)
        code, out = self.product.h("backup")
        self.assertEqual(code, 0, out)
        self.assertIn("SKIP unchanged", out)
        self.assertIn("PUSHED origin", out)
        self.assertEqual((len(self.snaps()), self.commits()), (1, 1), out)
        _, branch = self.git(self.hub, "branch", "--show-current")
        code, files = self.git(bare, "ls-tree", "-r", "--name-only", branch)
        self.assertEqual(code, 0, files)
        self.assertIn("MANIFEST.sha256", files)

    def test_a_failed_push_leaves_no_snapshot_and_no_commit(self):
        self.assertEqual(self.git(self.hub, "remote", "add", "origin", str(self.product.tmp.name) + "/missing.git")[0], 0)
        code, out = self.product.h("backup")
        self.assertEqual(code, 1, out)
        self.assertIn("push", out.lower())
        self.assertEqual(self.snaps(), [])
        self.assertEqual(self.commits(), 0)

    def test_a_failed_later_push_keeps_unrelated_hub_work(self):
        code, out = self.product.h("backup")
        self.assertEqual(code, 0, out)
        claude = self.hub / "CLAUDE.md"
        claude.write_text(claude.read_text() + "\nlocal edit\n")
        stray = self.hub / "notes.txt"
        stray.write_text("wip\n")
        self.assertEqual(self.git(self.hub, "add", "notes.txt")[0], 0)
        self.assertEqual(self.git(self.hub, "remote", "add", "origin", str(self.product.tmp.name) + "/missing.git")[0], 0)
        (self.product.main / ".harness" / "review-checks.md").write_text("changed\n")
        code, out = self.product.h("backup")
        self.assertEqual(code, 1, out)
        self.assertIn("push", out.lower())
        self.assertEqual(len(self.snaps()), 1)
        self.assertEqual(self.commits(), 1)
        self.assertIn("local edit", claude.read_text())
        self.assertEqual(stray.read_text(), "wip\n")
        _, staged = self.git(self.hub, "diff", "--cached", "--name-only")
        self.assertIn("notes.txt", staged.splitlines())

    def test_hub_ignore_rules_do_not_drop_snapshot_files(self):
        gitignore = self.hub / ".gitignore"
        gitignore.write_text(gitignore.read_text() + "*.local.json\n")
        pyc = self.product.main / ".harness" / "__pycache__"
        pyc.mkdir()
        (pyc / "x.pyc").write_bytes(b"pyc")
        code, out = self.product.h("backup")
        self.assertEqual(code, 0, out)
        _, files = self.git(self.hub, "ls-files")
        self.assertIn("settings.local.json", files)
        self.assertIn("x.pyc", files)
        manifest = self.snaps()[0] / "MANIFEST.sha256"
        self.assertIn("settings.local.json", manifest.read_text())
        self.assertIn("x.pyc", manifest.read_text())

    def test_skip_push_failure_names_the_existing_snapshot(self):
        code, out = self.product.h("backup")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.git(self.hub, "remote", "add", "origin", str(self.product.tmp.name) + "/missing.git")[0], 0)
        code, out = self.product.h("backup")
        self.assertEqual(code, 1, out)
        self.assertIn("existing snapshot", out)
        self.assertNotIn("snapshot committed but", out)
        self.assertEqual((len(self.snaps()), self.commits()), (1, 1))

    def test_a_failed_after_snapshot_does_not_keep_the_retro_record(self):
        code, out = self.product.h("retro", "size")
        self.assertEqual(code, 0, out)
        prose = int(re.search(r"PROSE (\d+)", out).group(1))
        self.assertEqual(self.git(self.hub, "remote", "add", "origin", str(self.product.tmp.name) + "/missing.git")[0], 0)
        record = Path(self.product.tmp.name) / "retro.json"
        record.write_text(json.dumps({"bytes_before": prose, "candidates": [
            {"id": "C2", "kind": "core", "decision": "PROPOSE", "escape": "ABC-3 fix", "change": "gate X", "why": "y"}]}))
        code, out = self.product.h("retro", "record", "--file", str(record))
        self.assertEqual(code, 1, out)
        self.assertNotIn("RETRO RECORDED", out)
        self.assertFalse((self.product.main / ".harness" / "retro.json").exists(), out)
        self.assertEqual(list((self.product.main / ".harness" / "retro").glob("proposals-*.md")), [])
        self.assertEqual(len(self.snaps()), 1)
        code, out = self.product.h("retro", "record", "--file", str(record))
        self.assertEqual(code, 1, out)
        self.assertFalse((self.product.main / ".harness" / "retro.json").exists(), out)
        self.assertEqual(len(self.snaps()), 1)

    def test_unchanged_backup_creates_no_folder_and_no_commit(self):
        code, out = self.product.h("backup")
        self.assertEqual(code, 0, out)
        self.assertEqual((len(self.snaps()), self.commits()), (1, 1), out)
        code, out = self.product.h("backup")
        self.assertEqual(code, 0, out)
        self.assertIn("SKIP unchanged", out)
        self.assertEqual((len(self.snaps()), self.commits()), (1, 1), out)

    def test_secret_file_and_content_still_refuse_and_leave_no_commit(self):
        (self.product.main / ".harness" / "deploy.pem").write_text("x")
        code, out = self.product.h("backup")
        self.assertEqual(code, 1, out)
        self.assertIn("deploy.pem", out)
        self.assertNotIn("BACKED UP", out)
        self.assertEqual((self.snaps(), self.commits()), ([], 0))
        (self.product.main / ".harness" / "deploy.pem").unlink()
        (self.product.main / ".harness" / "notes.md").write_text("API_TOKEN = abcdefghijklmnopqrstuvwxyz0123\n")
        code, out = self.product.h("backup")
        self.assertEqual(code, 1, out)
        self.assertIn("secret-named value", out)
        self.assertEqual((self.snaps(), self.commits()), ([], 0))

    def test_dest_override_does_not_write_or_commit_in_the_hub(self):
        dest = Path(self.product.tmp.name) / "elsewhere"
        code, out = self.product.h("backup", "--dest", str(dest))
        self.assertEqual(code, 0, out)
        snaps = sorted(p for p in dest.glob("*") if (p / "MANIFEST.sha256").is_file())
        self.assertEqual(len(snaps), 1, out)
        self.assertIn(str(snaps[0]), out)
        self.assertEqual(self.snaps(), [])
        self.assertEqual(self.commits(), 0)

    def test_restore_dry_runs_the_latest_snapshot(self):
        code, out = self.product.h("backup")
        self.assertEqual(code, 0, out)
        (self.product.main / ".harness" / "review-checks.md").write_text("changed by hand\n")
        code, out = self.product.h("backup")
        self.assertEqual(code, 0, out)
        snaps = self.snaps()
        self.assertEqual(len(snaps), 2, out)
        (self.product.main / ".harness" / "review-checks.md").write_text("dirty again\n")
        code, out = self.product.h("restore")
        self.assertEqual(code, 0, out)
        self.assertIn(f"DRY RUN from {snaps[-1].name}", out)
        self.assertIn("overwrite", out)
        self.assertNotIn("RESTORED", out)
        self.assertEqual((self.product.main / ".harness" / "review-checks.md").read_text(), "dirty again\n")

    def test_doctor_warns_when_the_hub_has_no_remote(self):
        code, out = self.product.h("doctor")
        self.assertEqual(code, 0, out)
        self.assertIn("DOCTOR OK", out)
        self.assertIn("WARN hub remote", out)
        self.assertIn("no remote", out)
        bare = Path(self.product.tmp.name) / "hub.git"
        self.assertEqual(subprocess.run(
            ["git", "init", "-q", "--bare", "-b", "main", str(bare)], env=self.product.env).returncode, 0)
        self.assertEqual(self.git(self.hub, "remote", "add", "origin", str(bare))[0], 0)
        code, out = self.product.h("doctor")
        self.assertEqual(code, 0, out)
        self.assertIn("DOCTOR OK", out)
        self.assertNotIn("WARN hub remote", out)

    def test_retro_leaves_a_snapshot_before_and_after_a_change(self):
        code, out = self.product.h("retro", "size")
        self.assertEqual(code, 0, out)
        before = self.snaps()
        self.assertEqual(len(before), 1, out)
        self.assertFalse((before[0] / ".harness" / "checks" / "extra.sh").exists())
        checks = self.product.main / ".harness" / "checks"
        checks.mkdir()
        (checks / "extra.sh").write_text("echo ok\n")
        prose = int(re.search(r"PROSE (\d+)", out).group(1))
        record = Path(self.product.tmp.name) / "retro.json"
        record.write_text(json.dumps({"bytes_before": prose, "candidates": []}))
        code, out = self.product.h("retro", "record", "--file", str(record))
        self.assertEqual(code, 0, out)
        self.assertIn("RETRO RECORDED", out)
        snaps = self.snaps()
        self.assertEqual(len(snaps), 2, out)
        self.assertEqual(self.commits(), 2, out)
        self.assertTrue((snaps[-1] / ".harness" / "checks" / "extra.sh").is_file())
        self.assertEqual((snaps[-1] / ".harness" / "checks" / "extra.sh").read_text(), "echo ok\n")
        self.assertIn("extra.sh", (snaps[-1] / "MANIFEST.sha256").read_text())
        self.assertNotIn("extra.sh", (snaps[0] / "MANIFEST.sha256").read_text())

    def test_a_refused_retro_does_not_take_the_after_snapshot(self):
        code, out = self.product.h("retro", "size")
        self.assertEqual(code, 0, out)
        prose = int(re.search(r"PROSE (\d+)", out).group(1))
        self.assertEqual(len(self.snaps()), 1, out)
        (self.product.main / ".harness" / "conventions.md").write_text("A new rule that adds bytes.\n" * 3)
        record = Path(self.product.tmp.name) / "retro.json"
        record.write_text(json.dumps({"bytes_before": prose, "candidates": []}))
        code, out = self.product.h("retro", "record", "--file", str(record))
        self.assertEqual(code, 1, out)
        self.assertIn("prose grew", out)
        self.assertEqual(len(self.snaps()), 1)
        self.assertEqual(self.commits(), 1)


class HomeBackup(unittest.TestCase):
    def test_without_a_hub_backup_stays_under_home(self):
        r = Repo()
        self.addCleanup(r.close)
        home = Path(r.tmp.name) / "home"
        home.mkdir()
        r.env["HOME"] = str(home)
        code, out = r.h("bootstrap", "--policy", "team")
        self.assertEqual(code, 0, out)
        code, out = r.h("backup")
        self.assertEqual(code, 0, out)
        dest = home / ".harness" / "backups" / r.main.name
        snaps = sorted(p for p in dest.glob("*") if (p / "MANIFEST.sha256").is_file())
        self.assertEqual(len(snaps), 1, out)
        self.assertIn(str(snaps[0]), out)

    def test_retro_without_a_hub_does_not_write_a_home_backup(self):
        r = Repo()
        self.addCleanup(r.close)
        home = Path(r.tmp.name) / "home"
        home.mkdir()
        r.env["HOME"] = str(home)
        code, out = r.h("retro", "size")
        self.assertEqual(code, 0, out)
        prose = int(re.search(r"PROSE (\d+)", out).group(1))
        record = Path(r.tmp.name) / "retro.json"
        record.write_text(json.dumps({"bytes_before": prose, "candidates": []}))
        code, out = r.h("retro", "record", "--file", str(record))
        self.assertEqual(code, 0, out)
        self.assertIn("RETRO RECORDED", out)
        self.assertEqual(list(home.rglob("*")), [])


if __name__ == "__main__":
    unittest.main()

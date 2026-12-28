"""JAC-6 gap closure 07: a repo-reality table before the ready marker."""
import json
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import GIT_ENV, PLUGIN, Repo
from test_hub import HubCase

TRIGGER = PLUGIN / "skills" / "build" / "scripts" / "trigger.py"
HUB = PLUGIN / "skills" / "hub" / "scripts" / "hub.py"

NOTES = "\n\nOwner's notes\n- agent: ready\n- repo: backend-b\n"


def described(body: str) -> str:
    return body.rstrip() + NOTES


def reality(rows: str) -> str:
    return "## Repo reality\n| Assumes | Where |\n| --- | --- |\n" + rows.strip() + "\n"


def run_trigger(source: Path, repo: Path | None = None, ticket: str = "ABC-7") -> tuple[int, str]:
    cmd = [sys.executable, str(TRIGGER), "check", ticket, "--from", str(source), "--owner", "u-owner"]
    if repo is not None:
        cmd += ["--repo", str(repo)]
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def write_ticket(path: Path, body: str) -> None:
    path.write_text(json.dumps({
        "id": "ABC-7",
        "assignee": "u-owner",
        "state_type": "started",
        "description": described(body),
        "description_history": [{"at": "2026-11-10T09:00:00Z", "editor": "u-owner"}],
    }))


def git_repo(root: Path, files: dict[str, str]) -> None:
    root.mkdir(parents=True)
    env = {**GIT_ENV, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "commit.gpgsign",
           "GIT_CONFIG_VALUE_0": "false"}
    subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True, env=env)
    for rel, text in files.items():
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True, env=env)
    subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", "init"], check=True, env=env)


class TriggerReality(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.ticket = self.dir / "ticket.json"
        self.repo = self.dir / "repo"

    def test_a_ready_ticket_with_no_table_is_refused(self):
        write_ticket(self.ticket, "## Goal\nSay hi.\n")
        code, out = run_trigger(self.ticket)
        self.assertEqual(code, 1, out)
        self.assertIn("REFUSE ABC-7", out)
        self.assertIn("## Repo reality", out)

    def test_a_file_line_missing_at_base_names_the_row(self):
        git_repo(self.repo, {"README.md": "demo\n"})
        write_ticket(self.ticket, reality("| Expense entry | Sources/Expense.swift:12 |"))
        code, out = run_trigger(self.ticket, self.repo)
        self.assertEqual(code, 1, out)
        self.assertIn("Expense entry", out)
        self.assertIn("Sources/Expense.swift:12", out)

    def test_a_line_past_the_end_of_a_base_file_names_the_row(self):
        git_repo(self.repo, {"README.md": "demo\n"})
        write_ticket(self.ticket, reality("| Readme | README.md:9 |"))
        code, out = run_trigger(self.ticket, self.repo)
        self.assertEqual(code, 1, out)
        self.assertIn("Readme", out)

    def test_a_file_that_exists_only_in_the_working_tree_is_not_base(self):
        git_repo(self.repo, {"README.md": "demo\n"})
        (self.repo / "Sources").mkdir()
        (self.repo / "Sources" / "Expense.swift").write_text("struct Expense {}\n")
        write_ticket(self.ticket, reality("| Expense entry | Sources/Expense.swift:1 |"))
        code, out = run_trigger(self.ticket, self.repo)
        self.assertEqual(code, 1, out)
        self.assertIn("Expense entry", out)

    def test_a_file_line_on_base_passes(self):
        git_repo(self.repo, {"README.md": "demo\n", "Sources/Expense.swift": "struct Expense {}\n"})
        write_ticket(self.ticket, reality("| Expense entry | Sources/Expense.swift:1 |"))
        code, out = run_trigger(self.ticket, self.repo)
        self.assertEqual(code, 0, out)
        self.assertIn("OK ABC-7", out)

    def test_missing_without_a_prerequisite_is_refused_and_with_one_passes(self):
        write_ticket(self.ticket, reality("| Transaction list | MISSING |"))
        code, out = run_trigger(self.ticket)
        self.assertEqual(code, 1, out)
        self.assertIn("Transaction list", out)
        self.assertIn("prerequisite", out)

        write_ticket(self.ticket, reality("| Transaction list | MISSING — prerequisite: IOS-9 |"))
        code, out = run_trigger(self.ticket)
        self.assertEqual(code, 0, out)
        self.assertIn("OK ABC-7", out)

    def test_a_path_named_missing_is_a_file_when_it_is_at_base(self):
        git_repo(self.repo, {"Missing.swift": "struct Missing {}\n"})
        write_ticket(self.ticket, reality("| Missing screen | Missing.swift:1 |"))
        code, out = run_trigger(self.ticket, self.repo)
        self.assertEqual(code, 0, out)
        self.assertIn("OK ABC-7", out)

    def test_the_configured_remote_is_the_base_not_another_remote(self):
        env = {**GIT_ENV, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "commit.gpgsign",
               "GIT_CONFIG_VALUE_0": "false"}
        upstream = self.dir / "upstream.git"
        origin = self.dir / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(upstream)], check=True, env=env)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True, env=env)
        git_repo(self.repo, {"README.md": "demo\n"})
        subprocess.run(["git", "-C", str(self.repo), "remote", "add", "upstream", str(upstream)], check=True, env=env)
        subprocess.run(["git", "-C", str(self.repo), "push", "-q", "upstream", "main"], check=True, env=env)
        (self.repo / "Sources").mkdir()
        (self.repo / "Sources" / "Expense.swift").write_text("struct Expense {}\n")
        subprocess.run(["git", "-C", str(self.repo), "add", "Sources/Expense.swift"], check=True, env=env)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-q", "-m", "expense"], check=True, env=env)
        subprocess.run(["git", "-C", str(self.repo), "remote", "add", "origin", str(origin)], check=True, env=env)
        subprocess.run(["git", "-C", str(self.repo), "push", "-q", "origin", "main"], check=True, env=env)
        cfg = self.repo / ".harness"
        cfg.mkdir()
        (cfg / "config.toml").write_text('[repo]\nbase = "main"\nremote = "upstream"\n')
        write_ticket(self.ticket, reality("| Expense entry | Sources/Expense.swift:1 |"))
        code, out = run_trigger(self.ticket, self.repo)
        self.assertEqual(code, 1, out)
        self.assertIn("Expense entry", out)

    def test_a_single_quoted_base_branch_is_the_one_that_is_checked(self):
        env = {**GIT_ENV, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "commit.gpgsign",
               "GIT_CONFIG_VALUE_0": "false"}
        origin = self.dir / "origin.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True, env=env)
        git_repo(self.repo, {"README.md": "demo\n"})
        subprocess.run(["git", "-C", str(self.repo), "checkout", "-q", "-b", "develop"], check=True, env=env)
        (self.repo / "Sources").mkdir()
        (self.repo / "Sources" / "Expense.swift").write_text("struct Expense {}\n")
        subprocess.run(["git", "-C", str(self.repo), "add", "Sources/Expense.swift"], check=True, env=env)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-q", "-m", "expense"], check=True, env=env)
        subprocess.run(["git", "-C", str(self.repo), "remote", "add", "origin", str(origin)], check=True, env=env)
        subprocess.run(["git", "-C", str(self.repo), "push", "-q", "origin", "develop"], check=True, env=env)
        cfg = self.repo / ".harness"
        cfg.mkdir()
        (cfg / "config.toml").write_text("[repo]\nbase = 'develop'\nremote = 'origin'\n")
        write_ticket(self.ticket, reality("| Expense entry | Sources/Expense.swift:1 |"))
        code, out = run_trigger(self.ticket, self.repo)
        self.assertEqual(code, 0, out)
        self.assertIn("OK ABC-7", out)


class HarnessReality(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    def init_with(self, body: str, *args: str) -> tuple[int, str]:
        path = Path(self.r.tmp.name) / "contract.md"
        path.write_text(body if body.endswith("\n") else body + "\n")
        return self.r.h("init", "ABC-1", "--contract", str(path), *args)

    def test_a_contract_with_no_table_is_refused_before_a_worktree(self):
        code, out = self.init_with("# ABC-1 — Greeting\n## Goal\nSay hi.\n## Open\nnone\n")
        self.assertEqual(code, 1, out)
        self.assertIn("## Repo reality", out)
        self.assertFalse(self.r.root.exists())
        self.assertFalse((self.r.main / "task" / "ABC-1" / "state.yaml").exists())

    def test_a_file_line_missing_at_base_names_the_row(self):
        code, out = self.init_with("# ABC-1\n" + reality("| Expense entry | Sources/Expense.swift:12 |"))
        self.assertEqual(code, 1, out)
        self.assertIn("Expense entry", out)
        self.assertFalse(self.r.root.exists())

    def test_a_file_line_on_base_passes(self):
        code, out = self.init_with("# ABC-1\n" + reality("| Greeting | README.md:1 |"))
        self.assertEqual(code, 0, out)
        self.assertIn("NEW ABC-1", out)

    def test_a_commit_that_was_not_pushed_is_not_base(self):
        (self.r.main / "Sources").mkdir()
        (self.r.main / "Sources" / "Expense.swift").write_text("struct Expense {}\n")
        self.r.sh("git", "add", "Sources/Expense.swift")
        self.r.sh("git", "commit", "-q", "-m", "local only")
        code, out = self.init_with("# ABC-1\n" + reality("| Expense entry | Sources/Expense.swift:1 |"))
        self.assertEqual(code, 1, out)
        self.assertIn("Expense entry", out)

    def test_missing_without_a_prerequisite_is_refused_and_with_one_passes(self):
        code, out = self.init_with("# ABC-1\n" + reality("| Transaction list | MISSING |"))
        self.assertEqual(code, 1, out)
        self.assertIn("Transaction list", out)

        code, out = self.init_with("# ABC-1\n" + reality("| Transaction list | MISSING — prerequisite: IOS-9 |"))
        self.assertEqual(code, 0, out)
        self.assertIn("NEW ABC-1", out)
        self.assertNotIn("no-reality-check", (self.r.run_dir / "journal.md").read_text())

    def test_a_fenced_example_does_not_hide_a_missing_row(self):
        body = (
            "# ABC-1\n```markdown\n## Repo reality\n| Assumes | Where |\n"
            "| --- | --- |\n| Greeting | MISSING — prerequisite: IOS-9 |\n```\n"
            + reality("| Expense entry | Sources/NoSuch.swift:1 |")
        )
        code, out = self.init_with(body)
        self.assertEqual(code, 1, out)
        self.assertIn("Expense entry", out)

    def test_an_unattended_run_cannot_skip_the_check(self):
        code, out = self.init_with(
            "# ABC-1 — Greeting\n## Goal\nSay hi.\n",
            "--unattended", "--no-reality-check",
        )
        self.assertEqual(code, 2, out)
        self.assertIn("--no-reality-check", out)
        self.assertFalse(self.r.root.exists())

    def test_no_reality_check_proceeds_and_journals_the_override(self):
        code, out = self.init_with(
            "# ABC-1 — Greeting\n## Goal\nSay hi.\n",
            "--no-reality-check",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("NEW ABC-1", out)
        self.assertTrue(self.r.root.exists())
        self.assertIn("--no-reality-check", (self.r.run_dir / "journal.md").read_text())


class HubReality(HubCase):
    def test_a_fake_cold_reader_writes_the_table_into_the_contract(self):
        self.add_product()
        contract = self.hub / "contract.md"
        contract.write_text("# ABC-1 — Greeting\n\n## Goal\nSay hi.\n")
        side = self.hub / "reader-argv.txt"
        reader = self.hub / "reader.py"
        reader.write_text(
            "import pathlib, sys\n"
            f"pathlib.Path({str(side)!r}).write_text('\\n'.join(sys.argv[1:]))\n"
            "print('| Assumes | Where |\\n| Greeting | README.md:1 |\\n')\n"
        )
        cmd = f"{shlex.quote(sys.executable)} {shlex.quote(str(reader))}"
        code, out = self.hb("reality", "app", str(contract), "--reader", cmd)
        self.assertEqual(code, 0, out)
        text = contract.read_text()
        self.assertIn("## Goal", text)
        self.assertIn("## Repo reality", text)
        self.assertIn("| Greeting | README.md:1 |", text)
        self.assertEqual(text.count("## Repo reality"), 1)
        self.assertIn(str(self.product.main), side.read_text())
        self.assertIn(str(contract), side.read_text())

        reader.write_text("print('| Assumes | Where |\\n| Fee line | MISSING — prerequisite: CHK-2 |\\n')\n")
        code, out = self.hb("reality", "app", str(contract), "--reader", cmd)
        self.assertEqual(code, 0, out)
        text = contract.read_text()
        self.assertEqual(text.count("## Repo reality"), 1)
        self.assertIn("CHK-2", text)
        self.assertNotIn("README.md:1", text)

    def test_a_failed_reader_leaves_the_contract_unchanged(self):
        self.add_product()
        contract = self.hub / "contract.md"
        original = "# ABC-1 — Greeting\n\n## Goal\nSay hi.\n"
        contract.write_text(original)
        reader = self.hub / "reader.py"
        reader.write_text("import sys\nsys.stderr.write('reader broke\\n')\nsys.exit(1)\n")
        cmd = f"{shlex.quote(sys.executable)} {shlex.quote(str(reader))}"
        code, out = self.hb("reality", "app", str(contract), "--reader", cmd)
        self.assertEqual(code, 1, out)
        self.assertIn("reader broke", out)
        self.assertEqual(contract.read_text(), original)


class Docs(unittest.TestCase):
    def test_spec_and_build_skill_describe_the_table_and_the_command(self):
        spec = (PLUGIN / "skills" / "hub" / "references" / "spec.md").read_text()
        start = (PLUGIN / "skills" / "build" / "references" / "start.md").read_text()
        contract = (PLUGIN / "skills" / "build" / "references" / "ticket-contract.md").read_text()
        self.assertIn("## Repo reality", spec)
        self.assertIn("hub reality", spec)
        self.assertIn("## Repo reality", start)
        self.assertIn("--no-reality-check", start)
        self.assertIn("hub reality", start)
        self.assertIn("## Repo reality", contract)
        self.assertIn("MISSING — prerequisite:", contract)


if __name__ == "__main__":
    unittest.main()

import ast
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import GUARD, LAUNCH, PLUGIN, Repo, fake_python_bin


class Guard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = Repo()
        cls.r.h("init", "ABC-1")

    @classmethod
    def tearDownClass(cls):
        cls.r.close()

    def blocked(self, tool, inp, cwd=None):
        code, err = self.r.guard(tool, inp, cwd)
        return code == 2, err

    def bash(self, cmd):
        return self.blocked("Bash", {"command": cmd})[0]

    def test_secrets_are_refused_everywhere(self):
        self.assertTrue(self.blocked("Read", {"file_path": "/x/.env"}, cwd="/tmp")[0])
        self.assertTrue(self.blocked("Read", {"file_path": "/x/.env.local"})[0])
        self.assertTrue(self.blocked("Read", {"file_path": "/x/server.pem"})[0])
        self.assertFalse(self.blocked("Read", {"file_path": "/x/.env.example"})[0])
        self.assertTrue(self.bash("cat .dev.vars"))
        self.assertTrue(self.bash("grep KEY .env"))
        self.assertFalse(self.bash("cp .env .worktrees/ABC-1/.env"))

    def test_shell_hygiene(self):
        self.assertTrue(self.bash("sh -c 'echo hi'"))
        self.assertTrue(self.bash("rm -rf $DIR/build"))
        self.assertTrue(self.bash("find ~ -name x"))
        self.assertTrue(self.bash("git add -A"))
        self.assertTrue(self.bash("git -C /r add ."))
        self.assertTrue(self.bash("git commit -am wip"))
        self.assertFalse(self.bash("git commit --amend --no-edit"))
        self.assertFalse(self.bash("git commit -m 'add a thing'"))
        self.assertFalse(self.bash("git add src/a.py README.md"))
        self.assertFalse(self.bash("rm -rf build/tmp"))

    def test_draft_only(self):
        self.assertTrue(self.bash("gh pr ready 12"))
        self.assertTrue(self.bash("gh pr merge 12 --squash"))
        self.assertTrue(self.bash("gh pr edit 12 --add-reviewer bob"))
        self.assertTrue(self.bash("git push --force origin x"))
        self.assertTrue(self.bash("git push -f"))
        self.assertTrue(self.bash("git push --force-with-lease origin x"))
        self.assertFalse(self.bash("git push --force-with-lease=harness/abc-1:0123abcd origin harness/abc-1"))
        self.assertFalse(self.bash("gh pr view 12"))

    def test_main_tree_edits_blocked_while_a_run_is_active(self):
        r = self.r
        blocked, err = self.blocked("Edit", {"file_path": str(r.main / "src" / "a.py")})
        self.assertTrue(blocked)
        self.assertIn("worktree", err)
        self.assertFalse(self.blocked("Edit", {"file_path": str(r.root / "src" / "a.py")})[0])
        self.assertFalse(self.blocked("Write", {"file_path": str(r.run_dir / "intent.md")})[0])

    def test_tracker_and_chat_writes_are_refused_inside_a_run(self):
        for tool in ("mcp__linear__save_issue", "mcp__claude_ai_Linear__create_comment",
                     "mcp__slack__post_message", "mcp__plugin_x_slack__send_message"):
            self.assertTrue(self.blocked(tool, {})[0], tool)
        for tool in ("mcp__linear__get_issue", "mcp__linear__list_issues", "mcp__slack__search_messages",
                     "mcp__other__save_thing"):
            self.assertFalse(self.blocked(tool, {})[0], tool)
        self.assertFalse(self.blocked("mcp__linear__save_issue", {}, cwd="/tmp")[0])

    def test_rules_other_than_secrets_stay_out_of_other_repos(self):
        self.assertFalse(self.blocked("Bash", {"command": "git add -A"}, cwd="/tmp")[0])

    def test_tower_session_refuses_writes_and_outbound(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        session = Path(tmp.name)
        (session / ".tower-session").write_text("readonly\n")
        blocked, err = self.blocked("Write", {"file_path": str(session / "x")}, cwd=session)
        self.assertTrue(blocked)
        self.assertIn("Tower", err)
        self.assertTrue(self.blocked("Edit", {"file_path": str(session / "x")}, cwd=session)[0])
        self.assertTrue(self.blocked("Bash", {"command": "curl https://example.com"}, cwd=session)[0])
        self.assertTrue(self.blocked("mcp__slack__post_message", {}, cwd=session)[0])
        self.assertTrue(self.blocked("mcp__linear__save_issue", {}, cwd=session)[0])
        self.assertFalse(self.blocked("Read", {"file_path": str(session / "x")}, cwd=session)[0])
        self.assertFalse(self.blocked("mcp__slack__search_messages", {}, cwd=session)[0])
        self.assertFalse(self.blocked("Write", {"file_path": "/tmp/x"}, cwd="/tmp")[0])

    def test_tower_slack_write_needs_an_owner_send_arm(self):
        """M4 first outward write: Slack write tools stay refused until Send arms the gate."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        session = Path(tmp.name)
        # Tower context without Send arm → refuse Slack writes
        # Repo.guard runs in a subprocess with a frozen env snapshot — set the flag there.
        self.r.env["HARNESS_TOWER"] = "1"
        self.addCleanup(self.r.env.pop, "HARNESS_TOWER", None)
        blocked, err = self.blocked("mcp__slack__post_message", {}, cwd=session)
        self.assertTrue(blocked)
        self.assertIn("Send", err)
        self.assertTrue(self.blocked("mcp__plugin_x_slack__send_message", {}, cwd=session)[0])
        self.assertFalse(self.blocked("mcp__slack__search_messages", {}, cwd=session)[0])
        # Armed Send gate → Slack write allowed (only this path may write outward)
        (session / ".tower-slack-send").write_text("armed\n")
        self.assertFalse(self.blocked("mcp__slack__post_message", {}, cwd=session)[0])


class HookLauncher(unittest.TestCase):
    """Ticket 02: hooks find Python 3.11+ and fail closed (test point A)."""

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        self.bin = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.bin, ignore_errors=True))

    def path_env(self, *, tools_only: bool = False):
        """PATH with only our fake bins; tools_only also keeps /usr/bin:/bin for git etc."""
        path = str(self.bin)
        if tools_only:
            path = os.pathsep.join([str(self.bin), "/usr/bin", "/bin"])
        return {**self.r.env, "PATH": path}

    def test_only_old_python3_refuses_guarded_read_with_install_message(self):
        fake_python_bin(self.bin, "python3", version="3.9")
        code, err = self.r.guard("Read", {"file_path": str(self.r.root / ".env")},
                                 cwd=self.r.root, env=self.path_env())
        self.assertEqual(code, 2, err)
        self.assertIn("Python 3.11", err)

    def test_versioned_python_runs_guard_as_today(self):
        fake_python_bin(self.bin, "python3", version="3.9")
        fake_python_bin(self.bin, "python3.12", real=sys.executable)
        code, err = self.r.guard("Read", {"file_path": str(self.r.root / ".env")},
                                 cwd=self.r.root, env=self.path_env(tools_only=True))
        self.assertEqual(code, 2, err)
        self.assertIn("secret", err.lower())
        self.assertNotIn("install", err.lower())

    def test_exception_inside_guard_exits_2(self):
        # tool_input as a non-dict makes the guard body raise AttributeError.
        code, err = self.r.guard("Read", "not-a-dict", cwd="/tmp")
        self.assertEqual(code, 2, err)
        self.assertTrue(err.strip(), "stderr should name the error")
        self.assertNotIn("allowed", err)

    def test_import_failure_inside_guard_exits_2(self):
        """Import errors in _run must refuse (exit 2), the D1 fail-closed case."""
        spec = importlib.util.spec_from_file_location("guard_import_ut", GUARD)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        class BlockHarness:
            def find_spec(self, fullname, path=None, target=None):
                if fullname == "harness" or fullname.startswith("harness."):
                    raise ImportError("forced missing harness")
                return None

        finder = BlockHarness()
        saved = {name: sys.modules.pop(name) for name in list(sys.modules)
                 if name == "harness" or name.startswith("harness.")}
        sys.meta_path.insert(0, finder)
        try:
            try:
                mod._run()
                self.fail("_run should not succeed with harness blocked")
            except SystemExit as e:
                self.fail(f"_run raised SystemExit {e.code} before wrapper; expected ImportError")
            except Exception as e:
                # Same control flow as guard's ``if __name__`` fail-closed wrapper.
                self.assertIsInstance(e, ImportError)
                err = f"harness guard error: {e}"
                code = 2
        finally:
            sys.meta_path.remove(finder)
            sys.modules.update(saved)
        self.assertEqual(code, 2)
        self.assertIn("forced missing harness", err)
        footer = GUARD.read_text().split('if __name__')[-1]
        self.assertIn("sys.exit(2)", footer)
        self.assertNotIn("allowed", footer)

    def test_launch_py_is_python39_syntax(self):
        src = LAUNCH.read_text()
        ast.parse(src, filename=str(LAUNCH), feature_version=(3, 9))
        # Prefer a real 3.9 compile when one exists on the machine.
        for name in ("python3.9", "python3.10"):
            exe = __import__("shutil").which(name)
            if not exe:
                continue
            p = subprocess.run([exe, "-m", "py_compile", str(LAUNCH)], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            break

    def test_session_end_with_no_suitable_python_exits_0(self):
        fake_python_bin(self.bin, "python3", version="3.9")
        code, out = self.r.session_end(env=self.path_env())
        self.assertEqual(code, 0, out)
        self.assertIn("Python 3.11", out)

    def test_doctor_prints_hooks_interpreter(self):
        self.r.h("bootstrap", "--policy", "solo")
        code, out = self.r.h("doctor")
        self.assertIn("hooks interpreter", out.lower())
        # On this machine the launcher must find the test runner's Python family.
        self.assertRegex(out, r"(?i)hooks interpreter.*python")


class HooksJson(unittest.TestCase):
    def test_hooks_json_uses_launcher_not_bare_python3_scripts(self):
        text = (PLUGIN / "hooks" / "hooks.json").read_text()
        data = json.loads(text)
        cmds = []
        for group in data["hooks"].values():
            for entry in group:
                for hook in entry.get("hooks", []):
                    cmds.append(hook["command"])
        self.assertTrue(cmds)
        for cmd in cmds:
            self.assertIn("launch.py", cmd, cmd)
            self.assertNotRegex(cmd, r'python3 -I "\$\{CLAUDE_PLUGIN_ROOT\}/hooks/(guard|api_session_end)\.py"')


if __name__ == "__main__":
    unittest.main()

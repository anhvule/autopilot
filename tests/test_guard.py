import ast
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import AS_OLD_PYTHON, GUARD, LAUNCH, PLUGIN, SESSION_END, Repo, fake_python_bin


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
        self.assertTrue(self.bash("env -S 'cat -- .env'"))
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

    def test_draft_only_by_another_route(self):
        pull = "repos/o/r/pulls/12"
        ready = "mutation { markPullRequestReadyForReview(input: {pullRequestId: 1}) { clientMutationId } }"
        query = self.r.main / "ready.graphql"
        query.write_text(ready)
        body = self.r.main / "body.json"
        body.write_text(json.dumps({"base": "release"}))
        for cmd in (
            "gh -R o/r pr ready 12", "gh pr -R o/r merge 12", 'gh "pr" merge 12',
            "gh pr edit 12 --base release", "gh pr edit 12 -B release",
            f"gh api -X PUT {pull}/merge", f"gh api {pull}/merge --method=PUT", f"gh api {pull}/merge -f merge_method=squash",
            f"gh api /{pull}/merge -XPUT", 'gh api -X PUT "repos/$R/pulls/$N/merge"', "echo 12 | xargs -I{} gh api -X PUT repos/o/r/pulls/{}/merge",
            f"X=$(gh api -X PUT {pull}/merge)", "gh api repos/o/r/merges -f base=main -f head=x",
            "gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=abc",
            f"gh api -X PATCH {pull} -f base=release", f"gh api -X PATCH {pull} -F draft=false",
            f"gh api -X PATCH {pull} --input {body}", f"gh api -X PATCH {pull} --input body.json",
            f"gh api -X PATCH {pull} --input /no/such/file", 'gh api -X PUT "$URL"',
            f'gh api graphql -f query="{ready}"', f"gh api graphql -F query=@{query}",
            "gh api graphql -F query=@-", 'gh api graphql -f query="$Q"',
            "gh api graphql --input - <<'EOF'\n{\"query\": \"mutation { mergePullRequest(input: {}) { x } }\"}\nEOF",
            "gh api graphql -f query='mutation { enablePullRequestAutoMerge(input: {}) { x } }'",
            "gh api graphql -f query='mutation($b: String!) { updatePullRequest(input: {pullRequestId: 1, baseRefName: $b}) { x } }'",
            f"curl -X PUT https://api.github.com/{pull}/merge",
            f"curl -X PATCH https://api.github.com/{pull} -d '{{\"base\": \"release\"}}'",
            f"curl https://api.github.com/graphql -d @{query}",
            f"gh api -X POST {pull}/ccr/ready_for_review", f"gh api -X PUT {pull}/ccr/auto_merge",
            "gh alias set land 'pr merge'",
        ):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.bash(cmd))
        for tool, inp in (("mcp__github__merge_pull_request", {"pullNumber": 12}),
                          ("mcp__github__update_pull_request", {"draft": False}),
                          ("mcp__github__update_pull_request", {"base": "release"})):
            with self.subTest(tool=tool, inp=inp):
                self.assertTrue(self.blocked(tool, inp)[0])

    def test_reads_and_other_writes_on_a_pr_still_pass(self):
        pull = "repos/o/r/pulls/12"
        for cmd in (
            f"gh api {pull}", f"gh api {pull}/merge", f"gh api -X GET {pull} -f per_page=5", f"gh api {pull}/comments --paginate",
            f"gh api {pull}/comments -f body='the base: see draft'", f"gh api -X PATCH {pull} -f title='A new title'",
            f"gh api -X PATCH {pull} -f body='base: main, draft: no'",
            "gh api repos/o/r/actions/runs/1/rerun -X POST", 'gh api "repos/$R/issues/1/comments" -f body=hi',
            "gh api graphql -f query='query { viewer { login } }' -f id=$ID",
            "gh pr edit 12 --title 'on a new base'", "gh pr create --draft --base main --title x",
            f"curl https://api.github.com/{pull}", "grep -rn markPullRequestReadyForReview src",
        ):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.bash(cmd))
        self.assertFalse(self.blocked("mcp__github__update_pull_request", {"title": "x"})[0])
        self.assertFalse(self.blocked("mcp__github__get_pull_request", {"pullNumber": 12})[0])

    def test_main_tree_edits_blocked_while_a_run_is_active(self):
        r = self.r
        blocked, err = self.blocked("Edit", {"file_path": str(r.main / "src" / "a.py")})
        self.assertTrue(blocked)
        self.assertIn("worktree", err)
        self.assertFalse(self.blocked("Edit", {"file_path": str(r.root / "src" / "a.py")})[0])
        self.assertFalse(self.blocked("Write", {"file_path": str(r.run_dir / "intent.md")})[0])

    def test_tracker_and_chat_writes_are_refused_inside_a_run(self):
        for tool in ("mcp__linear__save_issue", "mcp__claude_ai_Linear__create_comment",
                     "mcp__slack__post_message", "mcp__plugin_x_slack__send_message", "mcp__jira__jira_update_issue",
                     "mcp__claude_ai_Atlassian__editJiraIssue", "mcp__atlassian__addCommentToJiraIssue",
                     "mcp__atlassian__transitionJiraIssue", "mcp__atlassian__createJiraIssue"):
            self.assertTrue(self.blocked(tool, {})[0], tool)
        for tool in ("mcp__linear__get_issue", "mcp__linear__list_issues", "mcp__slack__search_messages",
                     "mcp__other__save_thing", "mcp__jira__jira_get_issue", "mcp__claude_ai_Atlassian__getJiraIssue",
                     "mcp__atlassian__searchJiraIssuesUsingJql"):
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
        self.assertTrue(self.blocked("mcp__atlassian__editJiraIssue", {}, cwd=session)[0])
        self.assertFalse(self.blocked("mcp__atlassian__getJiraIssue", {}, cwd=session)[0])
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
                                 cwd=self.r.root, env=self.path_env(), old=True)
        self.assertEqual(code, 2, err)
        self.assertIn("Python 3.11", err)

    def test_versioned_python_runs_guard_as_today(self):
        fake_python_bin(self.bin, "python3", version="3.9")
        fake_python_bin(self.bin, "python3.12", real=sys.executable)
        code, err = self.r.guard("Read", {"file_path": str(self.r.root / ".env")},
                                 cwd=self.r.root, env=self.path_env(tools_only=True), old=True)
        self.assertEqual(code, 2, err)
        self.assertIn("secret", err.lower())
        self.assertNotIn("install", err.lower())

    def test_exception_inside_guard_exits_2(self):
        # tool_input as a non-dict makes the guard body raise AttributeError.
        code, err = self.r.guard("Read", "not-a-dict", cwd="/tmp")
        self.assertEqual(code, 2, err)
        self.assertTrue(err.strip(), "stderr should name the error")
        self.assertNotIn("allowed", err)

    def raw(self, stdin, script=GUARD, *flags):
        p = subprocess.run([sys.executable, "-I", str(LAUNCH), *flags, str(script)], input=stdin,
                           env=self.r.env, capture_output=True, cwd=self.r.main)
        return p.returncode, p.stderr.decode()

    def test_an_event_the_guard_cannot_parse_is_refused(self):
        for stdin in (b"", b"not json", b"\xff\xfe{", b"[]", b"null", b"{}", b'{"tool_name": ""}',
                      b'{"tool_name": "Read", "tool_input": "x"}'):
            code, err = self.raw(stdin)
            self.assertEqual(code, 2, (stdin, err))
            self.assertEqual(len(err.strip().splitlines()), 1, (stdin, err))

    def set_adapter(self, name):
        cfg = self.r.main / ".harness" / "config.toml"
        cfg.write_text(cfg.read_text() + f'\n[adapter]\nname = "{name}"\n')

    def test_an_unknown_adapter_is_refused_by_the_guard_and_every_command(self):
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)
        self.set_adapter("ioss")
        code, err = self.r.guard("Read", {"file_path": str(self.r.main / "README.md")})
        self.assertEqual(code, 2, err)
        self.assertIn("unknown adapter 'ioss'", err)
        for args in (("state", "ABC-1"), ("checks", "ABC-1"), ("done", "ABC-1"), ("init", "ABC-1"), ("detect",)):
            code, out = self.r.h(*args)
            self.assertEqual(code, 2, (args, out))
            self.assertIn("unknown adapter 'ioss'", out, args)

    def test_doctor_reports_an_unknown_adapter(self):
        self.set_adapter("ioss")
        code, out = self.r.h("doctor")
        self.assertEqual(code, 2, out)
        self.assertRegex(out, r"FAIL config and adapter — unknown adapter 'ioss'")

    def test_bootstrap_can_replace_an_unknown_adapter(self):
        self.set_adapter("ioss")
        code, out = self.r.h("bootstrap", "--policy", "solo", "--adapter", "generic")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.r.h("detect")[0], 0)

    def broken_plugin(self, rel):
        """A copy of the plugin in which one module raises as it loads."""
        import shutil
        plugin = self.bin / "plugin"
        for part in ("hooks", "skills", "tower"):
            shutil.copytree(PLUGIN / part, plugin / part, ignore=shutil.ignore_patterns("__pycache__"))
        path = plugin / rel
        path.write_text("raise RuntimeError('broken on purpose')\n")
        return plugin

    def test_an_adapter_that_cannot_load_exits_2_everywhere(self):
        self.set_adapter("ios")
        plugin = self.broken_plugin("skills/build/scripts/adapters/ios.py")
        p = subprocess.run([sys.executable, str(plugin / "skills/build/scripts/harness.py"), "detect"],
                           cwd=self.r.main, env=self.r.env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("broken on purpose", p.stderr)
        event = json.dumps({"tool_name": "Read", "tool_input": {"file_path": "README.md"}, "cwd": str(self.r.main)})
        code, err = self.raw(event.encode(), plugin / "hooks/guard.py")
        self.assertEqual(code, 2, err)
        code, err = self.raw(b"{}", plugin / "hooks/api_session_end.py", "--session-end")
        self.assertEqual(code, 2, err)
        self.assertIn("broken on purpose", err)

    def test_session_end_never_exits_1(self):
        for stdin in (b"", b"not json", b"[]"):
            code, err = self.raw(stdin, SESSION_END, "--session-end")
            self.assertEqual(code, 0, (stdin, err))
        self.set_adapter("ioss")
        self.assertEqual(self.raw(b"{}", SESSION_END, "--session-end")[0], 0)

    def test_a_broken_finder_refuses(self):
        import shutil
        for name in ("launch.py", "guard.py"):
            shutil.copy(PLUGIN / "hooks" / name, self.bin / name)
        (self.bin / "py311.py").write_text("raise RuntimeError('broken')\n")
        p = subprocess.run([sys.executable, *AS_OLD_PYTHON, str(self.bin / "launch.py"), str(self.bin / "guard.py")],
                           input="{}", env=self.r.env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("Python 3.11", p.stderr)
        self.assertNotIn("Traceback", p.stderr)

    def test_import_failure_inside_guard_exits_2(self):
        """Import errors in _run must refuse (exit 2), the D1 fail-closed case."""
        spec = importlib.util.spec_from_file_location("guard_import_ut", GUARD)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        class BlockCore:
            def find_spec(self, fullname, path=None, target=None):
                if fullname == "core":
                    raise ImportError("forced missing core")
                return None

        finder = BlockCore()
        saved = {name: sys.modules.pop(name) for name in list(sys.modules) if name in ("core", "guard_rules")}
        sys.meta_path.insert(0, finder)
        try:
            try:
                mod._run()
                self.fail("_run should not succeed with core blocked")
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
        self.assertIn("forced missing core", err)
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
        code, out = self.r.session_end(env=self.path_env(), old=True)
        self.assertEqual(code, 0, out)
        self.assertIn("Python 3.11", out)

    def test_doctor_prints_hooks_interpreter(self):
        self.r.h("bootstrap", "--policy", "solo")
        code, out = self.r.h("doctor")
        self.assertIn("hooks interpreter", out.lower())
        # On this machine the launcher must find the test runner's Python family.
        self.assertRegex(out, r"(?i)hooks interpreter.*python")


class SecretReadPaths(unittest.TestCase):
    """Ticket 03: secret reads deny rules cannot express, through the hook (test point A)."""

    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    def guard(self, tool, inp, cwd=None):
        return self.r.guard(tool, inp, cwd=cwd or self.r.main)

    def bash(self, cmd):
        return self.guard("Bash", {"command": cmd})

    def track(self, rel, text="secret\n"):
        path = self.r.main / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.r.sh("git", "add", "-f", rel)
        self.r.sh("git", "commit", "-q", "-m", f"add {rel}")
        return rel

    def ignore(self, rel, text="secret\n"):
        gi = self.r.main / ".gitignore"
        prev = gi.read_text() if gi.exists() else ""
        gi.write_text(prev + rel + "\n")
        self.r.sh("git", "add", ".gitignore")
        self.r.sh("git", "commit", "-q", "-m", f"ignore {rel}")
        path = self.r.main / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return rel

    def assert_refused(self, code, err, filename):
        self.assertEqual(code, 2, err)
        self.assertIn(filename, err)
        self.assertIn("secret", err.lower())

    def test_grep_of_a_folder_holding_a_searchable_secret_names_the_file(self):
        self.track("id_rsa")
        code, err = self.guard("Grep", {"pattern": "KEY", "path": str(self.r.main)})
        self.assert_refused(code, err, "id_rsa")
        code, err = self.guard("Grep", {"pattern": "KEY"})
        self.assert_refused(code, err, "id_rsa")

    def test_grep_of_a_folder_with_no_searchable_secret_is_allowed(self):
        self.track("README.md", "hello\n")
        self.ignore(".env")
        self.track(".env.example", "EXAMPLE=1\n")
        code, err = self.guard("Grep", {"pattern": "hello", "path": str(self.r.main)})
        self.assertEqual(code, 0, err)
        code, err = self.guard("Grep", {"pattern": "hello"})
        self.assertEqual(code, 0, err)
        code, err = self.guard("Grep", {"pattern": "KEY", "path": str(self.r.main / "README.md")})
        self.assertEqual(code, 0, err)

    def test_grep_refuses_an_unignored_hidden_secret(self):
        self.track(".env", "SECRET=1\n")
        code, err = self.guard("Grep", {"pattern": "SECRET", "path": str(self.r.main)})
        self.assert_refused(code, err, ".env")
        code, err = self.guard("Grep", {"pattern": "SECRET"})
        self.assert_refused(code, err, ".env")
        (self.r.main / ".dev.vars").write_text("TOKEN=1\n")
        code, err = self.guard("Grep", {"pattern": "TOKEN"})
        self.assert_refused(code, err, ".dev.vars")

    def test_grep_of_a_hidden_directory_counts_a_secret_inside_it(self):
        self.track(".private/id_rsa")
        code, err = self.guard("Grep", {"pattern": "KEY"})
        self.assert_refused(code, err, "id_rsa")
        code, err = self.guard("Grep", {"pattern": "KEY", "path": str(self.r.main / ".private")})
        self.assert_refused(code, err, "id_rsa")

    def test_grep_refuses_an_untracked_secret_git_does_not_ignore(self):
        (self.r.main / "id_rsa").write_text("secret\n")
        code, err = self.guard("Grep", {"pattern": "KEY"})
        self.assert_refused(code, err, "id_rsa")

    def test_grep_outside_a_git_repo_refuses_a_visible_secret(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        (folder / "id_rsa").write_text("secret\n")
        (folder / "README.md").write_text("hi\n")
        code, err = self.guard("Grep", {"pattern": "KEY", "path": str(folder)}, cwd=folder)
        self.assert_refused(code, err, "id_rsa")
        (folder / "id_rsa").unlink()
        code, err = self.guard("Grep", {"pattern": "hi", "path": str(folder)}, cwd=folder)
        self.assertEqual(code, 0, err)
        (folder / ".env").write_text("SECRET=1\n")
        code, err = self.guard("Grep", {"pattern": "SECRET", "path": str(folder)}, cwd=folder)
        self.assert_refused(code, err, ".env")
        (folder / ".env").unlink()
        (folder / ".git").mkdir()
        (folder / ".git" / "id_rsa").write_text("secret\n")
        code, err = self.guard("Grep", {"pattern": "hi", "path": str(folder)}, cwd=folder)
        self.assertEqual(code, 0, err)

    def test_grep_skips_a_secret_its_glob_would_not_search(self):
        self.track("server.pem", "secret\n")
        code, err = self.guard("Grep", {"pattern": "KEY", "path": str(self.r.main), "glob": "*.md"})
        self.assertEqual(code, 0, err)
        for glob in ("*.{pem,key}", "*.pem,*.md"):
            code, err = self.guard("Grep", {"pattern": "KEY", "path": str(self.r.main), "glob": glob})
            self.assert_refused(code, err, "server.pem")

    def test_interpreter_one_liners_naming_a_secret_are_refused(self):
        for cmd in (
            "python -c \"open('.env').read()\"",
            "python3 -c 'open(\".dev.vars\").read()'",
            "node -e \"require('fs').readFileSync('server.pem')\"",
            "ruby -e 'File.read(\"id_rsa\")'",
            "perl -e 'open F, \"secrets.json\"'",
            "python3.12 -c \"open('.env').read()\"",
            "python -c'open(\".env\").read()'",
            "node -e'require(\"fs\").readFileSync(\".dev.vars\")'",
        ):
            code, err = self.bash(cmd)
            name = ".env" if ".env" in cmd else (
                ".dev.vars" if "dev.vars" in cmd else (
                    "server.pem" if "server.pem" in cmd else (
                        "id_rsa" if "id_rsa" in cmd else "secrets.json")))
            self.assert_refused(code, err, name)

    def test_interpreter_one_liner_naming_a_non_secret_is_allowed(self):
        for cmd in (
            "python -c \"open('README.md').read()\"",
            "python3 -c 'print(1)'",
            "node -e \"console.log('README.md')\"",
            "ruby -e 'puts File.read(\"README.md\")'",
            "perl -e 'print \"README.md\"'",
        ):
            code, err = self.bash(cmd)
            self.assertEqual(code, 0, err)

    def test_source_and_dot_of_a_secret_are_refused(self):
        for cmd in ("source .env", ". ./.env.local", "source src/id_rsa",
                    "source $'.env'", "source $\".env\"", r"source \.env"):
            code, err = self.bash(cmd)
            self.assertEqual(code, 2, err)
            self.assertTrue(".env" in err or "id_rsa" in err, err)

    def test_source_of_a_non_secret_is_allowed(self):
        for cmd in ("source README.md", ". ./.env.example", "source ./script.sh"):
            code, err = self.bash(cmd)
            self.assertEqual(code, 0, err)

    def test_redirection_from_a_secret_is_refused(self):
        for cmd in ("wc < .env", "sort <'id_rsa'", "python -c 'print(1)' < .dev.vars"):
            code, err = self.bash(cmd)
            self.assertEqual(code, 2, err)
            self.assertTrue(".env" in err or "id_rsa" in err or ".dev.vars" in err, err)

    def test_redirection_from_a_non_secret_is_allowed(self):
        for cmd in ("wc < README.md", "cat <<EOF\nhello\nEOF", "sort < .env.example"):
            code, err = self.bash(cmd)
            self.assertEqual(code, 0, err)

    def test_git_history_readers_on_a_secret_path_are_refused(self):
        for cmd, name in (
            ("git show .env", ".env"),
            ("git show HEAD:.dev.vars", ".dev.vars"),
            ("git diff -- id_rsa", "id_rsa"),
            ("git log -p -- server.pem", "server.pem"),
            ("git log --patch -- secrets.json", "secrets.json"),
            ("git cat-file -p HEAD:id_ed25519", "id_ed25519"),
            ("git show :0:.env", ".env"),
            ("git cat-file -p :0:.env", ".env"),
        ):
            code, err = self.bash(cmd)
            self.assert_refused(code, err, name)

    def test_git_history_readers_on_a_non_secret_path_are_allowed(self):
        for cmd in (
            "git show README.md",
            "git diff -- README.md",
            "git log -p -- README.md",
            "git log -- README.md",
            "git cat-file -t HEAD",
            "git status",
            "git diff",
            "git log -p",
            "git log -p -S .env",
            "git log -p --grep=.env",
        ):
            code, err = self.bash(cmd)
            self.assertEqual(code, 0, err)

    def test_printenv_env_and_set_with_a_sourced_secret_are_refused(self):
        for cmd in ("source .env && printenv", ". .env; env", "source id_rsa && set",
                    "bash -c 'source .env && printenv'"):
            code, err = self.bash(cmd)
            self.assertEqual(code, 2, err)
            self.assertTrue(".env" in err or "id_rsa" in err, err)

    def test_printenv_env_and_set_alone_are_allowed(self):
        for cmd in ("printenv", "env", "set -e", "source README.md && printenv"):
            code, err = self.bash(cmd)
            self.assertEqual(code, 0, err)

    def test_custom_secret_pattern_is_refused_the_same_way(self):
        cfg = self.r.main / ".harness" / "config.toml"
        cfg.write_text(cfg.read_text() + "\n[secrets]\npatterns = [\"credentials.json\"]\n")
        self.track("credentials.json", "{}\n")
        code, err = self.guard("Grep", {"pattern": "KEY", "path": str(self.r.main)})
        self.assert_refused(code, err, "credentials.json")
        code, err = self.bash("python -c \"open('credentials.json').read()\"")
        self.assert_refused(code, err, "credentials.json")
        code, err = self.bash("python -c \"open('README.md').read()\"")
        self.assertEqual(code, 0, err)

    def test_references_list_the_remaining_stated_limits(self):
        text = (PLUGIN / "skills" / "build" / "references" / "api.md").read_text()
        self.assertIn("## Stated limits", text)
        self.assertIn("printenv", text.lower())
        self.assertIn("variable", text.lower())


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

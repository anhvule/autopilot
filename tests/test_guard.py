import tempfile
import unittest
from pathlib import Path

from support import Repo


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


if __name__ == "__main__":
    unittest.main()

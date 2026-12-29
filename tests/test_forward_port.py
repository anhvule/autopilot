"""Incident investigation 07: a Hotfix is carried onto main as a second draft PR, proven again there."""
import json
import unittest
from pathlib import Path

from support import remembered
from test_hotfix import Release
from test_investigate import FIXED, HANDOFF, INTENT, PR_BODY, REPRO, TEST_GREET

PORT_BODY = """\
## What
Carries the greeting hotfix onto main.

## Proof
- A1 unit — the Reproduction fails on main before and passes here

## Notes
None.
"""


class Port(Release):
    """A Hotfix past the gate, with its fix committed and proven."""

    def hotfix(self):
        self.head = self.fixed()

    @remembered
    def fixed(self):
        self.release_branch()
        self.to_gate()
        self.assertEqual(self.go()[0], 0)
        (self.r.run_dir / "intent.md").write_text(INTENT)
        self.r.write("greet.py", FIXED)
        self.r.write("test_greet.py", TEST_GREET)
        self.r.write("README.md", "demo\nSee greet.\n")
        head = self.r.commit("greet.py", "test_greet.py", "README.md")
        code, out = self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--reproduction", "--cmd", REPRO)
        self.assertEqual(code, 0, out)
        return head

    def move_main(self, rel, text):
        (self.r.main / rel).write_text(text)
        self.r.sh("git", "add", rel)
        self.r.sh("git", "commit", "-q", "-m", f"main: {rel}")
        self.r.sh("git", "push", "-q", "origin", "main")

    def port(self):
        return self.r.h("forward-port", "ABC-1")

    def port_root(self):
        return Path(self.state("forward_port_worktree"))

    def port_git(self, *args):
        return self.r.sh("git", "-C", str(self.port_root()), *args)

    def prove_port(self, cmd=REPRO):
        return self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--reproduction", "--forward-port",
                        "--cmd", cmd)

    def port_row(self):
        return json.loads((self.r.run_dir / "verify" / "forward-port.jsonl").read_text().splitlines()[-1])

    def port_pr(self):
        (self.r.run_dir / "pr-body-port.md").write_text(PORT_BODY)
        return self.r.h("pr", "ABC-1", "--forward-port", "--title", "ABC-1: greet (main)",
                        "--body-file", str(self.r.run_dir / "pr-body-port.md"))

    def hotfix_pr(self):
        (self.r.run_dir / "pr-body.md").write_text(PR_BODY)
        code, out = self.pr()
        self.assertEqual(code, 0, out)

    @remembered
    def finish_the_hotfix(self):
        """Everything `done` wants apart from the Forward-port."""
        r = self.r
        for n, kind in enumerate(("plan", "code", "fresh"), 2):
            self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review(kind, self.head, n=n))[0], 0)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                             "--note", "README.md:1")[0], 0)
        self.hotfix_pr()
        (r.run_dir / "handoff.md").write_text(HANDOFF)

    def done(self):
        return self.r.h("done", "ABC-1")


class CarryOver(Port):
    def test_the_fix_is_cherry_picked_into_a_second_worktree_on_main(self):
        self.hotfix()
        code, out = self.port()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state("forward_port_branch"), "harness/abc-1-forward-port")
        self.assertEqual(self.port_git("branch", "--show-current"), "harness/abc-1-forward-port")
        self.assertEqual(self.state("forward_port_base_sha"), self.main_sha)
        self.assertEqual((self.port_root() / "greet.py").read_text(), FIXED)
        self.assertTrue((self.port_root() / "later.txt").exists())
        self.assertEqual(self.wt("rev-parse", "HEAD"), self.head)

    def test_a_later_commit_on_the_hotfix_is_picked_too(self):
        self.hotfix()
        self.assertEqual(self.port()[0], 0)
        self.r.write("note.txt", "review fix\n")
        self.r.commit("note.txt")
        code, out = self.port()
        self.assertEqual(code, 0, out)
        self.assertTrue((self.port_root() / "note.txt").exists())
        self.assertEqual(self.port_git("rev-list", "--count", f"{self.main_sha}..HEAD"), "2")

    def test_a_conflict_waits_on_the_owner_and_resolves_nothing(self):
        self.move_main("greet.py", "def greet():\n    return 'HEY'\n")
        self.hotfix()
        code, out = self.port()
        self.assertEqual(code, 3, out)
        self.assertIn("greet.py", out)
        self.assertEqual(self.state("waiting"), "owner")
        self.assertEqual(self.port_git("status", "--porcelain"), "")
        self.assertEqual(self.port_git("rev-parse", "HEAD"), self.state("forward_port_base_sha"))
        self.assertEqual(self.port()[0], 3)
        self.assertEqual(self.port_pr()[0], 1)
        # The owner resolves it themself.
        (self.port_root() / "greet.py").write_text(FIXED)
        self.port_git("add", "greet.py")
        self.port_git("checkout", self.head, "--", "test_greet.py", "README.md")
        self.port_git("commit", "-q", "-m", "port by hand")
        code, out = self.port()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state("waiting"), "")

    def test_a_later_conflict_resolved_by_the_owner_is_not_picked_again(self):
        self.move_main("note.txt", "main's note\n")
        self.hotfix()
        self.assertEqual(self.port()[0], 0)
        self.r.write("note.txt", "the hotfix's note\n")
        later = self.r.commit("note.txt")
        self.assertEqual(self.port()[0], 3)
        (self.port_root() / "note.txt").write_text("both notes\n")
        self.port_git("commit", "-q", "-am", "port by hand")
        code, out = self.port()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state("forward_port_picked"), later)
        self.assertEqual((self.port_root() / "note.txt").read_text(), "both notes\n")

    def test_only_a_hotfix_has_a_forward_port(self):
        self.to_gate()
        self.assertEqual(self.go("--base", "main")[0], 0)
        self.assertEqual(self.port()[0], 2)

    def test_there_is_nothing_to_carry_before_a_commit(self):
        self.release_branch()
        self.to_gate()
        self.assertEqual(self.go()[0], 0)
        self.assertEqual(self.port()[0], 1)


class ProvenAgain(Port):
    def test_the_reproduction_fails_on_main_before_and_passes_after(self):
        self.hotfix()
        self.assertEqual(self.port()[0], 0)
        code, out = self.prove_port()
        self.assertEqual(code, 0, out)
        row = self.port_row()
        self.assertEqual(row["result"], "pass")
        self.assertEqual(row["before"]["sha"], self.main_sha)
        self.assertNotEqual(row["before"]["exit"], 0)

    def test_a_main_that_never_had_the_bug_is_recorded_and_disclosed(self):
        self.move_main("greet.py", FIXED)
        self.hotfix()
        self.assertEqual(self.port()[0], 0)
        code, out = self.prove_port()
        self.assertEqual(code, 0, out)
        row = self.port_row()
        self.assertEqual((row["result"], row["never_on_main"]), ("not-verified", True))
        (self.r.run_dir / "handoff.md").write_text(HANDOFF)
        code, out = self.r.h("handoff-check", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("never had the bug", out)
        (self.r.run_dir / "handoff.md").write_text(HANDOFF + "- Forward-port: main never had the bug.\n")
        code, out = self.r.h("handoff-check", "ABC-1")
        self.assertNotIn("never had the bug", out)

    def test_a_fix_that_does_not_hold_on_main_fails(self):
        self.hotfix()
        self.assertEqual(self.port()[0], 0)
        (self.port_root() / "greet.py").write_text("def greet():\n    return 'Hi'\n")
        self.port_git("commit", "-q", "-am", "break")
        self.assertEqual(self.prove_port()[0], 1)
        self.assertEqual(self.port_row()["result"], "fail")
        self.assertEqual(self.port_pr()[0], 1)


class SecondPR(Port):
    def test_both_prs_are_drafts_and_the_second_targets_main(self):
        self.hotfix()
        self.hotfix_pr()
        self.assertEqual(self.port()[0], 0)
        self.assertEqual(self.port_pr()[0], 1)  # not proven on main yet
        self.assertEqual(self.prove_port()[0], 0)
        code, out = self.port_pr()
        self.assertEqual(code, 0, out)
        first = self.gh()
        second = first["more"][self.state("forward_port_pr")]
        self.assertEqual((first["base"], first["isDraft"]), ("release/1.4", True))
        self.assertEqual((second["base"], second["head"], second["isDraft"]),
                         ("main", "harness/abc-1-forward-port", True))
        self.assertNotEqual(self.state("pr"), self.state("forward_port_pr"))
        self.assertIn("UPDATED", self.port_pr()[1])

    def test_the_second_pr_comes_after_the_first(self):
        self.hotfix()
        self.assertEqual(self.port()[0], 0)
        self.assertEqual(self.prove_port()[0], 0)
        code, out = self.port_pr()
        self.assertEqual(code, 1, out)
        self.assertIn("Hotfix PR", out)

    def test_done_needs_the_forward_port_its_reproduction_and_its_pr(self):
        self.hotfix()
        self.finish_the_hotfix()
        code, out = self.done()
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL Forward-port", out)
        self.assertEqual(self.port()[0], 0)
        out = self.done()[1]
        self.assertIn("no Forward-port Reproduction", out)
        self.assertEqual(self.prove_port()[0], 0)
        out = self.done()[1]
        self.assertIn("no Forward-port PR", out)
        self.assertEqual(self.port_pr()[0], 0)
        code, out = self.done()
        self.assertEqual(code, 0, out)
        self.assertIn("PASS Forward-port", out)


class Cleanup(Port):
    def delivered(self):
        self.hotfix()
        self.hotfix_pr()
        self.assertEqual(self.port()[0], 0)
        self.assertEqual(self.prove_port()[0], 0)
        self.assertEqual(self.port_pr()[0], 0)

    def merge(self, *which):
        data = self.gh()
        for key in which:
            (data if key == "pr" else data["more"][self.state(key)])["state"] = "MERGED"
        self.r.gh_state.write_text(json.dumps(data))

    def test_cleanup_waits_for_both_and_removes_both(self):
        self.delivered()
        port = self.port_root()
        self.merge("pr")
        code, out = self.r.h("cleanup", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertTrue(port.exists() and self.r.root.exists())
        self.merge("forward_port_pr")
        code, out = self.r.h("cleanup", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertFalse(port.exists() or self.r.root.exists())
        self.assertEqual(self.r.sh("git", "branch", "--list", "harness/*", "hotfix/*"), "")


if __name__ == "__main__":
    unittest.main()

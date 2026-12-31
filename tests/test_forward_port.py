"""Incident investigation 07: a Hotfix is carried onto main as a second draft PR, proven again there."""
import json
import sys
import unittest
from pathlib import Path

from support import PLUGIN, remembered
from test_hotfix import Release
from test_investigate import FIXED, HANDOFF, INTENT, PR_BODY, REPRO, TEST_GREET

sys.path.insert(0, str(PLUGIN / "skills" / "build" / "scripts"))
import owner_token  # noqa: E402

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


class Choice(Port):
    """Live trial 1 fixes 06: main never had the code, so the owner chooses what becomes of the Forward-port."""
    NOTHING = "- Forward-port: nothing to port, main never had this code (the owner's choice).\n"

    def main_without(self, *names):
        self.r.sh("git", "rm", "-q", *names)
        self.r.sh("git", "commit", "-q", "-m", "main never had it")
        self.r.sh("git", "push", "-q", "origin", "main")

    def asked(self, *gone):
        self.hotfix()  # first: the gate reads the contract's citations on main
        self.main_without(*(gone or ("greet.py",)))
        code, out = self.port()
        self.assertEqual(code, 3, out)
        return out

    def waits(self):
        return self.state("waiting"), self.state("waiting_reason")

    def shown(self, of=owner_token.blocking_question):
        """What `status --json` has on the wait, once a pass has seen it."""
        rec = {"repo": "ios", "status": "blocked", "detail": f"ABC-1 needs you: {self.waits()[1]}"}
        return of("ABC-1", rec, {"ios": {"path": str(self.r.main)}})

    def choose(self, choice, words="main has no such screen"):
        code, out = self.r.token("forward-port", choice, words)
        self.assertEqual(code, 0, out)
        code, out = self.r.h("owner", "ABC-1", "forward-port", choice)
        self.assertEqual(code, 0, out)
        return out

    def journal(self):
        return (self.r.run_dir / "journal.md").read_text()


class Asks(Choice):
    def test_a_conflict_asks_and_names_both_choices(self):
        out = self.asked()
        waiting, reason = self.waits()
        self.assertEqual(waiting, "owner")
        self.assertIn("forward-port conflict in greet.py", reason)
        self.assertIn("nothing to port, or bring it to main?", reason)
        self.assertIn('harness owner-token ABC-1 forward-port nothing|bring "<their words>"', out)
        self.assertEqual(self.port_git("status", "--porcelain"), "")

    def test_a_conflict_is_named_also_when_main_has_none_of_the_files(self):
        self.asked("greet.py", "README.md")
        self.assertIn("forward-port conflict in", self.waits()[1])
        self.assertIn("by hand", self.shown()["choices"][1]["means"])  # so they know what the choice asks of them

    def test_it_asks_too_when_main_has_none_of_the_files_and_nothing_conflicts(self):
        self.release_branch()
        self.to_gate()
        self.assertEqual(self.go()[0], 0)
        self.r.write("shout.py", "LOUD = False\n")
        self.r.commit("shout.py")
        self.assertEqual(self.port()[0], 3)
        self.assertIn("none of the changed files (shout.py)", self.waits()[1])
        self.assertIn("nothing to port, or bring it to main?", self.waits()[1])
        self.assertEqual(self.port_git("rev-parse", "HEAD"), self.main_sha)
        self.choose("bring", "yes, main wants it")
        self.assertEqual(self.waits(), ("", ""))
        code, out = self.port()
        self.assertEqual(code, 0, out)
        self.assertTrue((self.port_root() / "shout.py").exists())

    def test_one_file_that_main_has_and_no_conflict_asks_nothing(self):
        self.hotfix()
        self.assertEqual(self.port()[0], 0)
        self.assertEqual(self.waits(), ("", ""))

    def test_status_shows_both_as_choices_and_no_tap(self):
        self.asked()
        found = self.shown()
        self.assertRegex(found.pop("mark"), r"\A[0-9a-f]{12}\Z")
        self.assertEqual((found["id"], found["text"]), ("forward-port", self.waits()[1]))
        self.assertEqual([c["text"] for c in found["choices"]], ["Nothing to port", "Bring it to main"])
        self.assertTrue(all(c["means"] for c in found["choices"]))
        self.assertEqual(self.shown(owner_token.open_question), {})

    def test_asking_again_keeps_the_same_question(self):
        self.asked()
        self.r.force_state(waiting_since="2027-01-01T00:00:00+00:00")
        mark = self.shown()["mark"]
        self.assertEqual(self.port()[0], 3)
        self.assertEqual(self.shown()["mark"], mark)

    def test_a_wait_an_older_version_left_is_the_same_question(self):
        self.asked()
        self.r.force_state(waiting_reason="forward-port conflict in greet.py")
        self.assertEqual(len(self.shown()["choices"]), 2)
        self.choose("nothing")
        self.assertEqual(self.waits(), ("", ""))


class OnlyTheOwner(Choice):
    def test_a_run_cannot_record_it(self):
        self.asked()
        before = (self.r.run_dir / "state.yaml").read_text()
        for args in (("owner", "ABC-1", "forward-port", "nothing"), ("owner", "ABC-1", "forward-port", "nothing", "they said so"),
                     ("owner", "ABC-1", "forward-port", "bring"), ("owner", "ABC-1", "forward-port"), ("wait", "ABC-1", "clear")):
            with self.subTest(args):
                code, out = self.r.h(*args)
                self.assertEqual(code, 1, out)
                self.assertIn("Owner token", out)
        self.assertNotEqual(self.r.h("state", "ABC-1", "--set", "forward_port_choice=nothing")[0], 0)
        self.assertEqual((self.r.run_dir / "state.yaml").read_text(), before)

    def test_a_clear_is_no_choice(self):
        self.asked()
        code, out = self.r.token("clear", "go on")
        self.assertEqual(code, 2, out)
        self.assertIn("harness owner-token ABC-1 forward-port", out)

    def test_the_token_carries_the_choice_and_their_words(self):
        self.asked()
        self.assertEqual(self.r.token("forward-port", "nothing")[0], 2)
        self.assertEqual(self.r.token("forward-port", "maybe", "hm")[0], 2)
        self.assertEqual(self.r.token("forward-port", "bring", "main needs it")[0], 0)
        code, out = self.r.h("owner", "ABC-1", "forward-port", "nothing")
        self.assertEqual(code, 1, out)
        self.assertIn("the token says", out)
        self.assertEqual(self.r.h("owner", "ABC-1", "forward-port")[0], 0)
        self.assertIn("main needs it", self.journal())

    def test_it_answers_only_a_question_that_was_asked(self):
        self.hotfix()
        self.assertEqual(self.r.token("forward-port", "nothing", "no")[0], 2)
        self.assertEqual(self.port()[0], 0)
        self.assertEqual(self.r.token("forward-port", "nothing", "no")[0], 2)

    def test_a_later_wait_is_not_answered_by_it(self):
        self.asked()
        self.assertEqual(self.r.token("forward-port", "nothing", "no")[0], 0)
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", "pick a colour")[0], 3)
        self.assertNotEqual(self.r.h("owner", "ABC-1", "forward-port", "nothing")[0], 0)
        self.assertEqual((self.waits(), self.state("forward_port_choice")), (("owner", "pick a colour"), ""))


class NothingToPort(Choice):
    def test_it_is_journaled_with_their_words_and_the_wait_ends(self):
        self.asked()
        out = self.choose("nothing")
        self.assertIn("nothing to port", out)
        self.assertEqual(self.waits(), ("", ""))
        self.assertRegex(self.journal(), r"\*\*decided\*\* .*nothing to port.*main has no such screen")

    def test_the_reproduction_is_recorded_as_not_applicable_with_the_reason(self):
        self.asked()
        self.choose("nothing")
        row = self.port_row()
        self.assertEqual((row["item"], row["method"], row["result"]), ("A1", "unit", "not-applicable"))
        self.assertIn("main has no such screen", row["note"])

    def test_no_second_pull_request_can_follow(self):
        self.asked()
        self.choose("nothing")
        self.hotfix_pr_says()
        code, out = self.port()
        self.assertEqual(code, 0, out)
        self.assertIn("nothing to port", out)
        for result in (self.prove_port(), self.port_pr()):
            self.assertEqual(result[0], 1, result[1])
            self.assertIn("nothing to port", result[1])
        self.assertEqual(self.gh().get("more", {}), {})

    def hotfix_pr_says(self, line=Choice.NOTHING):
        """The Hotfix's PR, with this line under `## Notes`."""
        (self.r.run_dir / "pr-body.md").write_text(PR_BODY.replace("None.\n", line or "None.\n"))
        return self.pr()

    def test_done_passes_without_one_once_the_body_and_the_handoff_say_it(self):
        self.asked()
        self.finish_the_hotfix()
        self.assertIn("waiting on the owner", self.done()[1])
        self.choose("nothing")
        code, out = self.done()
        self.assertEqual(code, 1, out)
        self.assertIn("PASS Forward-port", out)
        self.assertIn("the PR body must say it", out)
        self.assertIn("the handoff must say it", out)
        code, out = self.hotfix_pr_says("")
        self.assertEqual(code, 1, out)
        code, out = self.hotfix_pr_says()
        self.assertEqual(code, 0, out)
        (self.r.run_dir / "handoff.md").write_text(HANDOFF + self.NOTHING)
        code, out = self.done()
        self.assertEqual(code, 0, out)

    def test_cleanup_waits_for_no_second_pull_request(self):
        self.asked()
        self.hotfix_pr()
        self.choose("nothing")
        port, data = self.port_root(), self.gh()
        data["state"] = "MERGED"
        self.r.gh_state.write_text(json.dumps(data))
        code, out = self.r.h("cleanup", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertFalse(port.exists())
        self.assertEqual(self.r.sh("git", "branch", "--list", "harness/*", "hotfix/*"), "")

    def test_a_later_commit_on_the_hotfix_asks_nothing_again(self):
        self.asked()
        self.choose("nothing")
        self.r.write("greet.py", FIXED + "\n")
        self.r.commit("greet.py")
        self.assertEqual((self.port()[0], self.waits()), (0, ("", "")))

    def test_the_owner_can_change_their_mind(self):
        self.asked()
        self.choose("nothing")
        self.choose("bring", "after all")
        code, out = self.port()
        self.assertEqual((code, self.waits()[0]), (3, "owner"), out)
        self.assertIn("cherry-pick", self.waits()[1])
        self.choose("nothing", "no, leave it")
        self.assertEqual(self.waits(), ("", ""))

    def test_a_diagnosis_that_is_sent_back_takes_it_away(self):
        self.asked()
        self.choose("nothing")
        self.assertEqual(self.r.owner("redirect", "look at main too")[0], 0)
        self.assertEqual(self.state("forward_port_choice"), "")


class BringIt(Choice):
    def test_the_owner_resolves_it_by_hand_and_a_second_pull_request_follows(self):
        self.asked()
        out = self.choose("bring", "main needs it too")
        waiting, reason = self.waits()
        self.assertEqual(waiting, "owner")
        self.assertIn(f'git -C "{self.port_root()}" cherry-pick', reason)
        self.assertIn("cherry-pick", out)
        self.assertEqual(self.shown(), {})
        self.assertEqual(self.shown(owner_token.open_question)["verb"], "clear")
        code, out = self.port()
        self.assertEqual((code, self.waits()[1]), (3, reason), out)  # not asked again
        self.port_git("checkout", self.head, "--", "greet.py", "test_greet.py", "README.md")
        self.port_git("commit", "-q", "-m", "port by hand")
        code, out = self.port()
        self.assertEqual((code, self.waits()), (0, ("", "")), out)
        self.hotfix_pr()
        self.assertIn("no Forward-port Reproduction", self.done()[1])
        self.assertEqual(self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--reproduction", "--forward-port",
                                  "--result", "not-verified", "--note", "main has no greet.py to run it on")[0], 0)
        code, out = self.port_pr()
        self.assertEqual(code, 0, out)
        self.assertEqual(list(self.gh()["more"]), [self.state("forward_port_pr")])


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

"""pr lifecycle 03: an owner `fix` starts from a check that failed on the PR head the owner saw."""
import json
import sys
import unittest
from pathlib import Path

from support import HARNESS, PLUGIN
from test_ci import WithCI
from test_harness import HANDOFF, PASSING_TEST, PR_BODY
from test_stale_base import move_base
from test_verifier import Claimed

sys.path.insert(0, str(HARNESS.parent))
import verification  # noqa: E402

CHECK = "python3 test_greet{n}.py"
SAID = "- The Reproduction of fix {n} is not-verified: {why}\n"


def check(word, name="greet"):
    return (f"import sys\nsys.path.insert(0, '.')\nfrom greet import {name}\nprint('Ran 1 tests')\n"
            f"assert '{word}' in {name}()\n")


class Fixes(Claimed):
    """A run that claimed done, and an owner who then reports a problem."""

    def setUp(self):
        super().setUp()
        self.claim()
        self.mine()
        self.first = self.covered = self.head()
        self.n = 1

    def mine(self):
        """The run's own session is back at work."""
        (self.r.run_dir / ".lock").unlink(missing_ok=True)

    def report(self, words="greet is wrong"):
        code, out = self.r.owner("fix", words, "--layer", "verify")
        self.assertEqual(code, 0, out)
        return out

    def fixes(self):
        return verification.fixes(self.r.main, "ABC-1")

    def change(self, text, *tests, body=""):
        r = self.r
        r.write("greet.py", body or f"def greet():\n    return {text!r}\n")
        for n, source in tests:
            r.write(f"test_greet{n}.py", source)
        return r.commit("greet.py", *(f"test_greet{n}.py" for n, _ in tests))

    def reproduce(self, n=1, *extra, item="A1", method="unit", cmd=""):
        return self.r.h("prove", "ABC-1", item, "--method", method, "--reproduction",
                        "--cmd", cmd or CHECK.format(n=n), *extra)

    def redeliver(self, body="", handoff=""):
        """Everything but the Reproduction, then `done`."""
        r, head = self.r, self.head()
        if head != self.covered:
            self.n += 1
            path = r.review("fresh", head, n=self.n, start=self.covered)
            code, out = r.h("review", "ABC-1", "record", "--file", path)
            self.assertEqual(code, 0, out)
            self.covered = head
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                             "--note", "README.md:1")[0], 0)
        (r.run_dir / "pr-body.md").write_text(PR_BODY.replace("\n## Notes", f"{body}\n## Notes"))
        (r.run_dir / "handoff.md").write_text(HANDOFF + handoff)
        code, out = r.h("pr", "ABC-1", "--title", "t", "--body-file", str(r.run_dir / "pr-body.md"))
        if code:
            return code, out
        return r.h("done", "ABC-1")

    def judged(self):
        self.held_elsewhere()
        code, out = self.verify()
        self.mine()
        return code, out

    def rows(self):
        return [json.loads(line) for line in (self.r.run_dir / "verify" / "owner-fix.jsonl").read_text().splitlines()]

    def forge(self, **values):
        """A row as `prove` writes it, changed by hand."""
        path = self.r.run_dir / "verify" / "owner-fix.jsonl"
        with path.open("a") as f:
            f.write(json.dumps({**self.rows()[-1], **values}) + "\n")


class Pinning(Fixes):
    def test_the_pinned_head_is_the_one_the_owner_saw_when_minting(self):
        self.assertEqual(self.r.token("fix", "wrong", "--layer", "verify")[0], 0)
        later = self.push("other.py")
        code, out = self.r.h("owner", "ABC-1", "fix")
        self.assertEqual(code, 0, out)
        self.assertIn(f"FIX 1 pinned at {self.first[:12]}", out)
        [fix] = self.fixes()
        self.assertEqual((fix["n"], fix["head"], fix["words"]), (1, self.first, "wrong"))
        self.assertNotEqual(fix["head"], later)

    def test_no_token_is_minted_when_the_pr_head_cannot_be_read(self):
        self.gh(headRefOid="")
        code, out = self.r.token("fix", "wrong", "--layer", "verify")
        self.assertEqual(code, 1, out)
        self.assertIn("cannot read the head of", out)
        self.assertEqual(verification.live_tokens(self.r.main, "ABC-1", "fix"), [])

    def test_a_head_that_only_the_remote_has_is_fetched(self):
        other = Path(self.r.tmp.name) / "owner"
        self.r.sh("git", "clone", "-q", "-b", "harness/abc-1", str(self.r.origin), str(other))
        (other / "more.txt").write_text("x")
        self.r.sh("git", "add", "more.txt", cwd=other)
        self.r.sh("git", "commit", "-q", "-m", "by the owner", cwd=other)
        self.r.sh("git", "push", "-q", cwd=other)
        self.report()
        self.assertEqual(self.fixes()[0]["head"], self.r.sh("git", "rev-parse", "HEAD", cwd=other))
        self.r.sh("git", "cat-file", "-e", self.fixes()[0]["head"])

    def test_a_token_replaced_before_it_was_used_pins_nothing(self):
        self.assertEqual(self.r.token("fix", "one", "--layer", "verify")[0], 0)
        self.report("two")
        self.assertEqual([fix["words"] for fix in self.fixes()], ["two"])

    def test_a_fix_from_an_older_version_asks_for_no_reproduction(self):
        verification.add_token(self.r.main, "ABC-1", "fix", {"words": "old", "layer": "verify"}, "owner")
        self.assertEqual(self.r.h("owner", "ABC-1", "fix")[0], 0)
        self.assertEqual(self.fixes(), [])
        self.change("hello")
        code, out = self.redeliver()
        self.assertEqual(code, 0, out)
        self.assertNotIn("owner fix", out)
        self.assertEqual(self.judged()[0], 0)

    def test_an_incident_run_is_not_pinned(self):
        self.r.force_state(kind="investigate")
        self.assertNotIn("FIX 1", self.report())
        self.assertEqual(self.fixes(), [])

    def test_a_fix_on_another_pr_is_not_this_ones(self):
        self.report()
        self.r.force_state(pr="https://github.com/acme/repo/pull/9")
        code, out = self.reproduce()
        self.assertEqual(code, 2, out)
        self.assertIn("no open owner fix", out)

    def test_an_altered_store_is_not_read_as_no_fix(self):
        self.report()
        [path] = Path(self.r.env["HARNESS_HOME"]).glob("verifications/*/_fixes/ABC-1.json")
        path.write_text(path.read_text().replace("greet is wrong", "nothing"))
        code, out = self.redeliver()
        self.assertEqual(code, 1, out)
        self.assertIn("cannot be trusted", out)


class BeforeAPr(Claimed):
    def test_a_fix_before_the_pr_has_no_head_to_pin(self):
        self.start()
        code, out = self.r.owner("fix", "wrong plan", "--layer", "plan")
        self.assertEqual(code, 0, out)
        self.assertEqual(verification.fixes(self.r.main, "ABC-1"), [])

    def test_an_ordinary_run_has_no_reproduction(self):
        self.start()
        code, out = self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--reproduction", "--cmd", PASSING_TEST)
        self.assertEqual(code, 2, out)
        self.assertIn("not an investigate run", out)
        self.assertIn("no open owner fix", out)
        code, out = self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--owner-fix", "1", "--cmd", PASSING_TEST)
        self.assertEqual(code, 2, out)


class Reproduced(Fixes):
    def test_red_before_and_green_after_is_a_pass_the_verifier_repeats(self):
        self.report()
        self.change("hello", (1, check("hello")))
        code, out = self.reproduce()
        self.assertEqual(code, 0, out)
        self.assertIn(f"BEFORE-FIX 1 {self.first[:12]} exit 1 with test_greet1.py", out)
        self.assertEqual((self.rows()[-1]["result"], self.rows()[-1]["fix"]), ("pass", 1))
        code, out = self.redeliver()
        self.assertEqual(code, 0, out)
        self.assertIn("PASS owner fix reproduced", out)
        self.assertIsNone(self.fixes()[0].get("closed"))  # a claim closes nothing
        code, out = self.judged()
        self.assertEqual(code, 0, out)
        self.assertIn("PASS fix 1 Reproduction", out)
        [row] = self.record()["reproductions"]
        self.assertEqual((row["fix"], row["head"], row["result"]), (1, self.first, "PASS"))
        self.assertEqual(self.fixes()[0]["closed"], self.head())
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertNotIn("owner fix", out)

    def test_a_check_that_fails_after_the_fix_is_a_failure(self):
        self.report()
        self.change("hullo", (1, check("hello")))
        self.assertEqual(self.reproduce()[0], 1)
        code, out = self.redeliver()
        self.assertEqual(code, 1, out)
        self.assertIn("fix 1: the Reproduction fails on this build", out)

    def test_a_check_that_passed_before_is_not_verified_and_both_texts_say_so(self):
        self.report()
        self.change("hi there", (1, check("hi")))
        code, out = self.reproduce()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.rows()[-1]["result"], "not-verified")
        self.assertIn("did not reproduce before the fix", out)
        said = SAID.format(n=1, why="it was already green")
        code, out = self.redeliver(handoff=said)
        self.assertEqual(code, 1, out)
        self.assertIn("PR REFUSED", out)
        self.assertIn("`## Proof` must say it, on one line: the Reproduction of fix 1 is not-verified", out)
        code, out = self.redeliver(body=said)
        self.assertEqual(code, 1, out)
        self.assertIn("the handoff must say it, on one line: the Reproduction of fix 1 is not-verified", out)
        code, out = self.redeliver(body=said, handoff=said)
        self.assertEqual(code, 0, out)
        code, out = self.judged()
        self.assertEqual(code, 0, out)
        self.assertIn("NOT-VERIFIED fix 1 Reproduction", out)

    def test_a_pass_beside_not_verified_is_refused(self):
        self.report()
        self.change("hi there", (1, check("hi")))
        self.assertEqual(self.reproduce()[0], 0)
        code, out = self.redeliver(body="- The Reproduction of fix 1 — PASS, not-verified before\n",
                                   handoff=SAID.format(n=1, why="x"))
        self.assertEqual(code, 1, out)
        self.assertIn("the Reproduction of fix 1 is not-verified", out)

    def test_a_bug_no_check_can_show_needs_a_note_and_no_token(self):
        self.report()
        self.change("hello")
        none = ("prove", "ABC-1", "A1", "--method", "unit", "--reproduction", "--result", "not-verified")
        self.assertEqual(self.r.h(*none)[0], 2)
        self.assertEqual(self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--reproduction", "--result", "pass")[0], 2)
        code, out = self.r.h(*none, "--note", "only on the owner's phone")
        self.assertEqual(code, 0, out)
        said = SAID.format(n=1, why="only on the owner's phone")
        code, out = self.redeliver(body=said, handoff=said)
        self.assertEqual(code, 0, out)

    def test_done_refuses_a_fix_with_neither(self):
        self.report()
        self.change("hello")
        code, out = self.redeliver()
        self.assertEqual(code, 1, out)
        self.assertIn("fix 1: no Reproduction proof", out)

    def test_a_fix_with_no_new_commit_is_not_delivered_on_the_old_verification(self):
        self.assertEqual(self.judged()[0], 0)
        self.report()
        code, out = self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--reproduction", "--result", "not-verified",
                             "--note", "works as designed")
        self.assertEqual(code, 0, out)
        said = SAID.format(n=1, why="works as designed")
        code, out = self.redeliver(body=said, handoff=said)
        self.assertEqual(code, 0, out)
        self.assertIn("CLAIM only", out)
        self.assertEqual(self.judged()[0], 0)
        self.assertEqual(self.fixes()[0]["closed"], self.first)

    def test_the_items_own_proof_stands_beside_it(self):
        self.report()
        self.change("hi there", (1, check("hi")))
        self.assertEqual(self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(self.reproduce()[0], 0)
        out = self.r.h("verify-index", "ABC-1")[1]
        self.assertNotIn("not verified", out)

    def test_the_bug_may_be_about_an_item_with_another_method(self):
        self.report()
        self.change("hello", (1, check("hello")))
        code, out = self.reproduce(item="A2")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.rows()[-1]["result"], "pass")

    def test_a_command_that_calls_the_runs_server_is_refused(self):
        self.report()
        code, out = self.reproduce(method="api", cmd="curl localhost:{port}/x")
        self.assertEqual(code, 2, out)
        self.assertIn("not the head before the fix", out)


class TwoFixes(Fixes):
    def test_each_is_pinned_and_reproduced_on_its_own(self):
        self.report("no hello")
        second = self.change("hello", (1, check("hello")))
        self.r.sh("git", "-C", str(self.r.root), "push", "-q", "origin", "HEAD")
        self.assertIn(f"FIX 2 pinned at {second[:12]}", self.report("no world"))
        self.assertEqual([fix["head"] for fix in self.fixes()], [self.first, second])
        self.change("hello world", (2, check("world")))
        self.assertEqual(self.reproduce(1)[0], 0)  # the oldest one with none
        code, out = self.redeliver()
        self.assertEqual(code, 1, out)
        self.assertIn("fix 2: no Reproduction proof", out)
        self.assertNotIn("fix 1:", out)
        code, out = self.reproduce(1)  # aimed at fix 2 now
        self.assertEqual(code, 1, out)
        self.assertIn("is fix 1's Reproduction", out)
        code, out = self.reproduce(2)
        self.assertEqual(code, 0, out)
        self.assertEqual((self.rows()[-1]["fix"], self.rows()[-1]["before"]["sha"]), (2, second))
        self.assertEqual(self.reproduce(2, "--owner-fix", "3")[0], 2)
        code, out = self.redeliver()
        self.assertEqual(code, 0, out)
        code, out = self.judged()
        self.assertEqual(code, 0, out)
        self.assertEqual([(row["fix"], row["head"], row["result"]) for row in self.record()["reproductions"]],
                         [(1, self.first, "PASS"), (2, second, "PASS")])

    def test_one_check_written_down_for_both_is_sent_back(self):
        self.report("one")
        self.report("two")
        self.change("hello", (1, check("hello")))
        self.assertEqual(self.reproduce(1)[0], 0)
        self.forge(fix=2)
        self.assertEqual(self.redeliver()[0], 0)
        code, out = self.judged()
        self.assertEqual(code, 1, out)
        self.assertIn("fix 1 and fix 2 rest on the same command", out)


class Synced(Fixes):
    def test_a_sync_moves_no_pin_and_asks_for_the_reproduction_again(self):
        self.report()
        self.change("hello", (1, check("hello")))
        self.assertEqual(self.reproduce()[0], 0)
        move_base(self.r, "other.txt")
        code, out = self.r.h("sync", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.fixes()[0]["head"], self.first)
        code, out = self.redeliver()
        self.assertEqual(code, 1, out)
        self.assertIn("fix 1: no Reproduction proof", out)
        code, out = self.reproduce()
        self.assertEqual(code, 0, out)
        self.assertIn(f"BEFORE-FIX 1 {self.first[:12]}", out)
        self.assertEqual(self.redeliver()[0], 0)
        code, out = self.judged()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.record()["reproductions"][0]["head"], self.first)


class Verified(Fixes):
    """The Verifier decides it again, and believes no row."""

    def claimed(self, source, body="", text="hi there", said="", **forged):
        self.report()
        self.change(text, (1, source), body=body)
        self.assertEqual(self.reproduce()[0], 0)
        self.forge(result="pass", note="", **forged)
        code, out = self.redeliver(body=said)
        self.assertEqual(code, 0, out)
        return self.judged()

    def test_a_forged_pass_that_never_failed_before_is_sent_back(self):
        code, out = self.claimed(check("hi"))
        self.assertEqual(code, 1, out)
        self.assertIn("fix 1: the Reproduction passes on the head before the fix", out)
        self.assertEqual(self.overstated(), [("reproduction", "fix 1")])
        self.assertIn("SENT BACK", out)
        self.assertIsNone(self.fixes()[0].get("closed"))
        self.assertIn("owner fix reproduced", self.r.h("done", "ABC-1")[1])

    def test_one_that_fails_on_the_pr_head_is_sent_back(self):
        code, out = self.claimed(check("hi"), cmd="python3 -c \"print('Ran 1 tests'); exit(1)\"",
                                 replay="python3 -c \"print('Ran 1 tests'); exit(1)\"")
        self.assertEqual(code, 1, out)
        self.assertIn("fix 1: the Reproduction does not hold on the PR head", out)
        self.assertEqual(self.overstated(), [("reproduction", "fix 1")])

    NEW = "def greet():\n    return 'hi'\n\n\ndef wave():\n    return 'hi'\n"

    def test_one_that_cannot_run_before_the_fix_is_run_attested_and_the_pr_says_so(self):
        code, out = self.claimed(check("hi", "wave"), body=self.NEW)
        self.assertEqual(code, 1, out)
        self.assertIn("RUN-ATTESTED fix 1 Reproduction", out)
        self.assertIn("`## Proof` must say it, on one line: the Reproduction of fix 1 is Run-attested", out)
        self.assertEqual(self.overstated(), [])

    def test_run_attested_and_said_so_passes(self):
        code, out = self.claimed(check("hi", "wave"), body=self.NEW,
                                 said="- The Reproduction of fix 1 is Run-attested: `wave` is new\n")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.record()["reproductions"][0]["result"], "RUN-ATTESTED")

    def test_an_api_check_is_run_here_though_the_adapter_has_no_server(self):
        self.report()
        self.change("hello", (1, check("hello")))
        code, out = self.reproduce(method="api")
        self.assertEqual(code, 0, out)
        self.assertNotIn("Run-attested", out)
        code, out = self.redeliver()
        self.assertEqual(code, 0, out)
        code, out = self.judged()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.record()["reproductions"][0]["result"], "PASS")

    def test_a_forged_api_pass_is_sent_back(self):
        code, out = self.claimed(check("hi"), method="api", said="- The Reproduction of fix 1 is Run-attested: api\n")
        self.assertEqual(code, 1, out)
        self.assertIn("fix 1: the Reproduction passes on the head before the fix", out)
        self.assertEqual(self.overstated(), [("reproduction", "fix 1")])

    def test_damaged_rows_count_as_none_and_can_be_proven_again(self):
        self.report()
        self.change("hello", (1, check("hello")))
        self.assertEqual(self.reproduce()[0], 0)
        good = self.rows()[-1]
        path = self.r.run_dir / "verify" / "owner-fix.jsonl"
        path.write_text("not json\n[1]\n" + json.dumps({k: v for k, v in good.items() if k != "build"}) + "\n"
                        + json.dumps({**good, "fix": [1]}) + "\n")
        code, out = self.redeliver()
        self.assertEqual(code, 1, out)
        self.assertIn("fix 1: no Reproduction proof", out)
        self.assertEqual(self.reproduce()[0], 0)
        self.assertEqual(self.redeliver()[0], 0)
        self.assertEqual(self.judged()[0], 0)

    def test_a_missing_row_is_sent_back(self):
        self.report()
        self.change("hello", (1, check("hello")))
        self.assertEqual(self.reproduce()[0], 0)
        self.assertEqual(self.redeliver()[0], 0)
        (self.r.run_dir / "verify" / "owner-fix.jsonl").unlink()
        code, out = self.judged()
        self.assertEqual(code, 1, out)
        self.assertIn("fix 1: the run recorded no Reproduction", out)


class CountedCI(Fixes, WithCI):
    """CI has no pins: its pass replaces the checks and the replay, and not the Reproduction."""

    def judged(self):
        code, log = self.ci()
        self.assertEqual(code, 0, log)
        self.published(log)
        code, out = super().judged()
        self.assertIn("its checks and replay count", out)
        return code, out

    def test_the_reproduction_still_runs_here(self):
        self.report()
        self.change("hello", (1, check("hello")))
        self.assertEqual(self.reproduce()[0], 0)
        self.assertEqual(self.redeliver()[0], 0)
        code, out = self.judged()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.record()["reproductions"][0]["result"], "PASS")

    def test_a_forged_one_is_still_sent_back(self):
        self.report()
        self.change("hi there", (1, check("hi")))
        self.assertEqual(self.reproduce()[0], 0)
        self.forge(result="pass", note="")
        self.assertEqual(self.redeliver()[0], 0)
        code, out = self.judged()
        self.assertEqual(code, 1, out)
        self.assertIn("the Reproduction passes on the head before the fix", out)


class Texts(unittest.TestCase):
    def test_the_fix_step_states_the_rule(self):
        text = (PLUGIN / "skills" / "build" / "references" / "after-pr.md").read_text()
        step = text.split("## `--fix`", 1)[1].split("\n## ", 1)[0]
        self.assertNotIn("where you can", step)
        for said in ("--reproduction", "--owner-fix", "not-verified", "Run-attested"):
            self.assertIn(said, step)

    def test_the_glossary_covers_an_owner_fix(self):
        text = (PLUGIN / "CONTEXT.md").read_text()
        block = next(b for b in text.split("\n\n") if b.startswith("**Reproduction**"))
        self.assertIn("owner `fix`", block)

    def test_the_guard_knows_the_file(self):
        import gate_guard
        self.assertIn("verify/owner-fix.jsonl", gate_guard.GATE_FILES)


if __name__ == "__main__":
    unittest.main()

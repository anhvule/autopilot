"""pr lifecycle 03: a `--fix` starts from a check that failed before the fix."""
import json
import unittest

from test_harness import HANDOFF, PASSING_TEST, PR_BODY, LifecycleBase

CHECK = "python3 test_greet{n}.py"


def check(word):
    return f"import sys\nsys.path.insert(0, '.')\nfrom greet import greet\nprint('Ran 1 tests')\nassert '{word}' in greet()\n"


class OwnerFix(LifecycleBase):
    def delivered(self):
        head = self.start()
        self.r.h("lane", "ABC-1")
        self.deliver(head)
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)

    def report(self):
        code, out = self.r.h("owner", "ABC-1", "fix", "greet is wrong", "--layer", "verify")
        self.assertEqual(code, 0, out)

    def change(self, text, *tests):
        r = self.r
        r.write("greet.py", f"def greet():\n    return {text!r}\n")
        for n, word in tests:
            r.write(f"test_greet{n}.py", check(word))
        return r.commit("greet.py", *(f"test_greet{n}.py" for n, _ in tests))

    def reproduce(self, n=1, *extra, item="A1"):
        return self.r.h("prove", "ABC-1", item, "--method", "unit", "--reproduction",
                        "--cmd", CHECK.format(n=n), *extra)

    def redeliver(self, head, handoff=HANDOFF, prove_a1=False):
        r = self.r
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, n=9))[0], 0)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        if prove_a1:
            self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                             "--note", "README.md:1")[0], 0)
        code, out = r.h("pr", "ABC-1", "--title", "t", "--body-file", str(r.run_dir / "pr-body.md"))
        self.assertEqual(code, 0, out)
        (r.run_dir / "handoff.md").write_text(handoff)
        return r.h("done", "ABC-1")

    def last_row(self):
        lines = (self.r.run_dir / "verify" / "proofs.jsonl").read_text().splitlines()
        return [json.loads(line) for line in lines if '"fix"' in line][-1]

    def test_an_ordinary_run_has_no_reproduction(self):
        self.start()
        code, out = self.reproduce()
        self.assertEqual(code, 2, out)
        self.assertIn("no open owner fix", out)

    def test_red_before_and_green_after_passes(self):
        self.delivered()
        self.report()
        head = self.change("hello", (1, "hello"))
        code, out = self.reproduce()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.last_row()["result"], "pass")
        code, out = self.redeliver(head)
        self.assertEqual(code, 0, out)
        self.assertIn("PASS owner fix reproduced", out)

    def test_a_check_that_passed_before_is_not_verified_and_disclosed(self):
        self.delivered()
        self.report()
        head = self.change("hi there", (1, "hi"))
        code, out = self.reproduce()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.last_row()["result"], "not-verified")
        self.assertIn("did not reproduce before the fix", out)
        code, out = self.redeliver(head)
        self.assertEqual(code, 1, out)
        self.assertIn("Reproduction of fix 1 is not-verified", out)
        (self.r.run_dir / "handoff.md").write_text(
            HANDOFF + "- The Reproduction of fix 1 is not-verified: A1 was already green.\n")
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)

    def test_done_refuses_a_fix_with_no_proof(self):
        self.delivered()
        self.report()
        head = self.change("hello")
        code, out = self.redeliver(head, prove_a1=True)
        self.assertEqual(code, 1, out)
        self.assertIn("fix 1: no Reproduction proof", out)

    def test_two_fixes_are_pinned_and_proven_separately(self):
        self.delivered()
        self.report()
        first = self.change("hello", (1, "hello"))
        self.r.sh("git", "-C", str(self.r.root), "push", "-q", "origin", "HEAD")
        self.report()
        state = self.r.h("state", "ABC-1", "--get", "fix_from_sha")[1].strip().split(",")
        self.assertEqual(len(state), 2)
        self.assertNotEqual(state[0], state[1])
        self.assertEqual(state[1], first)
        head = self.change("hello world", (2, "world"))
        self.assertEqual(self.reproduce(1)[0], 0)
        code, out = self.redeliver(head)
        self.assertEqual(code, 1, out)
        self.assertIn("fix 2: no Reproduction proof", out)
        self.assertNotIn("fix 1:", out)
        code, out = self.reproduce(1)  # now aimed at fix 2 by default
        self.assertEqual(code, 1, out)
        self.assertIn("fix 1's Reproduction", out)
        code, out = self.reproduce(2, item="A1")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.last_row()["fix"], self.last_row()["result"]), (2, "pass"))
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()

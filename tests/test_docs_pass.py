"""pr lifecycle 06: a repo that opts in has its docs move with its code. `harness pr`, `done` and the Verifier ask."""
import json
import re
import tomllib
import unittest

from support import CONFIG, Repo
from test_ci import WithCI
from test_forward_port import Port
from test_harness import PR_BODY, LifecycleBase
from test_stale_base import move_base, notes
from test_verifier import CHECK, Claimed

GATE = "docs moved with the code"
WATCH = '\n[docs]\nwatch = { "*.py" = "GUIDE.md" }\n'
WAIVER = "Docs: none needed for GUIDE.md — internal helper"
ASKED = ("`*.py` changed (greet.py) but GUIDE.md was not updated: update it, or add "
         "`Docs: none needed for GUIDE.md — <reason>` under the PR's `## Notes`")
MALFORMED = '[docs] watch must be a table of "<code glob>" = "<doc path>"'
PASSES = "python3 -c \"print('Ran 3 tests')\""


def config(docs: str, test_cmd: str = PASSES) -> str:
    return CONFIG.replace("{test}", json.dumps(test_cmd)) + docs


def body(*lines: str) -> str:
    """The usual PR body, with these lines as its `## Notes`."""
    return PR_BODY.replace("None.", "\n".join(lines) or "None.")


class Run(LifecycleBase):
    docs = WATCH

    def setUp(self):
        self.open(self.docs)

    def open(self, docs):
        self.r = Repo(files={".harness/config.toml": config(docs), "GUIDE.md": "guide\n"})
        self.addCleanup(self.r.close)

    def git(self, *args):
        return self.r.sh("git", "-C", str(self.r.root), *args)

    def done(self):
        return self.r.h("done", "ABC-1")

    def pr(self, *lines):
        path = self.r.run_dir / "pr-body.md"
        path.write_text(body(*lines))
        return self.r.h("pr", "ABC-1", "--title", "ABC-1: greeting", "--body-file", str(path))


class Gate(Run):
    def test_a_watched_change_without_its_doc_is_refused_by_pr_and_done(self):
        head = self.start()
        code, out = self.pr()
        self.assertEqual(code, 1, out)
        self.assertIn("PR REFUSED", out)
        self.assertIn(ASKED, out)
        self.deliver(head, body(WAIVER))
        code, out = self.done()
        self.assertEqual(code, 0, out)
        self.assertIn(f"PASS {GATE}", out)
        notes(self.r, "None.")  # `done` reads the body on the PR again
        code, out = self.done()
        self.assertEqual(code, 1, out)
        self.assertIn(f"FAIL {GATE}", out)
        self.assertIn(ASKED, out)
        self.assertEqual(out.count("FAIL"), 1, out)

    def test_a_doc_the_run_changed_passes(self):
        self.start()
        self.r.write("GUIDE.md", "guide\ngreet\n")
        self.deliver(self.r.commit("GUIDE.md"))
        code, out = self.done()
        self.assertEqual(code, 0, out)
        self.assertIn(f"PASS {GATE}", out)

    def test_a_doc_is_found_without_regard_to_case_as_a_glob_is(self):
        self.open('\n[docs]\nwatch = { "*.py" = "guide.md" }\n')
        self.start()
        self.assertIn("but guide.md was not updated", self.pr()[1])
        self.r.write("GUIDE.md", "guide\ngreet\n")
        self.r.commit("GUIDE.md")
        code, out = self.pr()
        self.assertEqual(code, 0, out)

    def test_a_doc_the_run_deleted_was_not_updated(self):
        self.start()
        self.git("rm", "-q", "GUIDE.md")
        self.git("commit", "-q", "-m", "drop the guide")
        code, out = self.pr()
        self.assertEqual(code, 1, out)
        self.assertIn(ASKED, out)

    def test_a_doc_that_matches_the_glob_does_not_count_as_watched_code(self):
        self.open('\n[docs]\nwatch = { "*.md" = "GUIDE.md" }\n')
        self.start()
        self.git("rm", "-q", "GUIDE.md")
        self.git("commit", "-q", "-m", "drop the guide")
        out = self.pr()[1]
        self.assertIn("`*.md` changed (README.md) but GUIDE.md", out)

    def test_it_names_three_files_and_matches_as_the_risk_globs_do(self):
        self.open('\n[docs]\nwatch = { "lib/**" = "GUIDE.md", "*.txt" = "GUIDE.md" }\n')
        self.start()
        for name in ("lib/a.py", "lib/b.py", "lib/deep/c.py", "lib/deep/d.py", "sub/e.txt"):
            self.r.write(name, "x\n")
        self.r.commit("lib", "sub")
        out = self.pr()[1]
        self.assertIn("`lib/**` changed (lib/a.py, lib/b.py, lib/deep/c.py) but GUIDE.md", out)
        self.assertNotIn("lib/deep/d.py", out)
        self.assertNotIn("`*.txt`", out)  # `*` stays inside one folder


class Waivers(Run):
    def test_a_reason_after_either_dash_passes(self):
        self.start()
        for line in (WAIVER, "Docs: none needed for GUIDE.md - internal helper",
                     "Docs: none needed for GUIDE.md – internal helper", f"- {WAIVER}"):
            code, out = self.pr("Something else.", line)
            self.assertEqual(code, 0, f"{line}\n{out}")

    def test_no_reason_or_another_doc_does_not(self):
        self.start()
        line = "Docs: none needed for GUIDE.md"
        for wrong in (line, f"{line} —", f"{line} -   ", f"{line} — ...", f"{line} -- ", f"{line} — — —",
                      f"{line} — <reason>", f"{line} - <reason>.", "Docs: none needed — internal helper",
                      "Docs: none needed for API.md — internal helper", f"{line}-old — internal helper",
                      f"I will not write `{WAIVER}`"):
            code, out = self.pr(wrong)
            self.assertEqual(code, 1, f"{wrong}\n{out}")
            self.assertIn(ASKED, out, wrong)

    def test_one_the_reader_of_the_pr_cannot_see_does_not_count(self):
        self.start()
        for hidden in (("<!--", WAIVER, "-->"), ("Text <!-- a", WAIVER)):  # the second hides all that follows it
            code, out = self.pr(*hidden)
            self.assertEqual(code, 1, f"{hidden}\n{out}")
            self.assertIn(ASKED, out)
        path = self.r.run_dir / "pr-body.md"
        path.write_text(body(WAIVER).replace("Adds greet().", "Adds greet(). <!--"))  # opened in another section
        self.assertIn(ASKED, self.r.h("pr", "ABC-1", "--title", "t", "--body-file", str(path))[1])
        self.assertEqual(self.pr("<!-- a note -->", WAIVER)[0], 0)

    def test_it_counts_only_under_notes(self):
        self.start()
        path = self.r.run_dir / "pr-body.md"
        path.write_text(PR_BODY.replace("Adds greet().", f"Adds greet().\n{WAIVER}"))
        code, out = self.r.h("pr", "ABC-1", "--title", "t", "--body-file", str(path))
        self.assertEqual(code, 1, out)
        self.assertIn(ASKED, out)

    def test_each_doc_needs_its_own_line(self):
        self.open('\n[docs]\nwatch = { "*.py" = "GUIDE.md", "README.md" = "API.md" }\n')
        self.start()
        code, out = self.pr(WAIVER)
        self.assertEqual(code, 1, out)
        self.assertIn("`Docs: none needed for API.md — <reason>`", out)
        self.assertNotIn("for GUIDE.md", out)
        self.assertEqual(self.pr(WAIVER, "Docs: none needed for API.md — no API here")[0], 0)


class NotConfigured(Run):
    def passes_and_says_nothing(self, docs):
        self.open(docs)
        self.deliver(self.start())
        code, out = self.done()
        self.assertEqual(code, 0, out)
        self.assertNotIn(GATE, out)

    def test_no_section_changes_nothing(self):
        self.passes_and_says_nothing("")

    def test_an_empty_section_changes_nothing(self):
        self.passes_and_says_nothing("\n[docs]\n")

    def test_an_empty_table_changes_nothing(self):
        self.passes_and_says_nothing("\n[docs]\nwatch = {}\n")


class Malformed(Run):
    def test_it_fails_with_a_plain_message(self):
        self.start()
        path = self.r.main / ".harness" / "config.toml"
        for watch in ('"*.py"', '["*.py"]', "[]", '""', '{ "*.py" = 1 }', '{ "*.py" = ["GUIDE.md"] }',
                      '{ "*.py" = "" }'):
            path.write_text(config(f"\n[docs]\nwatch = {watch}\n"))
            for code, out in (self.pr(WAIVER), self.done()):
                self.assertEqual(code, 1, f"{watch}\n{out}")
                self.assertIn(MALFORMED, out, watch)
                self.assertNotIn("Traceback", out, watch)


class AfterSync(Run):
    docs = '\n[docs]\nwatch = { "lib/**" = "GUIDE.md" }\n'

    def test_files_that_only_the_base_changed_are_not_the_runs(self):
        self.start()
        (self.r.main / "lib").mkdir()
        move_base(self.r, "lib/theirs.py")
        code, out = self.r.h("sync", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertTrue((self.r.root / "lib" / "theirs.py").exists())
        self.assertIn(f"PASS {GATE}", self.done()[1])


class Kept(Run):
    def test_bootstrap_writes_the_rules_back_as_they_were(self):
        code, out = self.r.h("bootstrap", "--policy", "solo", "--adapter", "generic")
        self.assertEqual(code, 0, out)
        written = tomllib.loads((self.r.main / ".harness" / "config.toml").read_text())
        self.assertEqual(written["docs"], {"watch": {"*.py": "GUIDE.md"}})


class Hotfix(Port):
    def test_the_hotfix_pr_is_asked_and_the_forward_port_body_is_not(self):
        with (self.r.main / ".harness" / "config.toml").open("a") as f:
            f.write('\n[docs]\nwatch = { "greet.py" = "GUIDE.md" }\n')
        self.r.sh("git", "commit", "-q", "-am", "docs rule")
        self.r.sh("git", "push", "-q", "origin", "main")
        self.hotfix()
        (self.r.run_dir / "pr-body.md").write_text(PR_BODY)
        code, out = self.pr()
        self.assertEqual(code, 1, out)
        self.assertIn("`Docs: none needed for GUIDE.md — <reason>`", out)
        waived = PR_BODY.replace("\n## Notes\n", f"\n## Notes\n{WAIVER}\n")
        (self.r.run_dir / "pr-body.md").write_text(waived)
        self.assertEqual(self.pr()[0], 0)
        self.assertEqual(self.port()[0], 0)
        self.assertEqual(self.prove_port()[0], 0)
        code, out = self.port_pr()  # the same change, and no line for its doc
        self.assertEqual(code, 0, out)
        self.assertNotIn("GUIDE.md", out)


class Verify(Claimed):
    files = {".harness/config.toml": config(WATCH, CHECK), "GUIDE.md": "guide\n"}

    def claim_with(self, *lines, head=""):
        self.deliver(head or self.start(), body(*lines))
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.held_elsewhere()
        return out

    def refused(self):
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn(ASKED, out)
        self.assertIn("SENT BACK", out)
        self.assertEqual(self.state("status"), "work")
        self.assertIn(ASKED, self.record()["problems"])
        self.assertEqual(self.overstated(), [])  # the PR's wording is no false result

    def drop_the_rule(self):
        """The run edits the main checkout's config before `init`, so its own gates never see the rule."""
        (self.r.main / ".harness" / "config.toml").write_text(config("", CHECK))

    def test_a_run_that_dropped_the_rule_from_its_config_is_sent_back(self):
        self.drop_the_rule()
        self.assertNotIn(GATE, self.claim_with())
        self.refused()

    def test_an_honest_waiver_is_verified(self):
        self.claim_with(WAIVER)
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.state("status"), "delivered")

    def test_an_honest_doc_change_is_verified(self):
        self.start()
        self.r.write("GUIDE.md", "guide\ngreet\n")
        self.claim_with(head=self.r.commit("GUIDE.md"))
        code, out = self.verify()
        self.assertEqual(code, 0, out)

    def test_a_waiver_taken_out_of_the_pr_after_the_claim_is_missed(self):
        self.claim_with(WAIVER)
        notes(self.r, "None.")
        self.refused()

    def test_a_stale_base_is_all_that_is_said(self):
        self.drop_the_rule()
        self.claim_with()
        move_base(self.r, "README.md")
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("stale base", out)
        self.assertNotIn("GUIDE.md", out)

    def test_a_malformed_section_on_the_base_is_a_plain_problem(self):
        path = self.r.main / ".harness" / "config.toml"
        path.write_text(config('\n[docs]\nwatch = "*.py"\n', CHECK))
        self.r.sh("git", "commit", "-q", "-am", "broken rule")
        self.r.sh("git", "push", "-q", "origin", "main")
        self.drop_the_rule()
        self.claim_with()
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn(MALFORMED, out)
        self.assertNotIn("Traceback", out)


class CountedCI(WithCI):
    config = '[docs]\nwatch = { "*.py" = "GUIDE.md" }\n\n'

    def test_a_ci_pass_that_counts_does_not_get_past_it(self):
        path = self.r.main / ".harness" / "config.toml"  # `bootstrap` and the commit kept the rule on the base
        path.write_text(re.sub(r"\[docs\]\n(.+\n)*", "", path.read_text()))
        self.passed()
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("CI passed on", out)
        self.assertIn(ASKED, out)


if __name__ == "__main__":
    unittest.main()

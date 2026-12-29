"""pr lifecycle 02: the PR body says how hard to read it, and a script decides."""
import json
import unittest

from support import remembered
from test_harness import HANDOFF, INTENT, PASSING_TEST, PR_BODY, LifecycleBase


class Risk(LifecycleBase):
    @remembered
    def ready(self, areas="none", touches=None, extra=()):
        r = self.r
        self.start()
        for rel in extra:
            r.write(rel, "x = 1\n")
        head = r.commit(*extra) if extra else r.sh("git", "-C", str(r.root), "rev-parse", "HEAD")
        intent = INTENT
        if areas != "none":
            intent = intent.replace("- A1 [unit]", f"- A1 [unit, risk:{areas}]")
        (r.run_dir / "intent.md").write_text(f"Risk areas: {areas}\n{intent}")
        code, out = r.h("lane", "ABC-1", *(["--touches", touches] if touches else []))
        self.assertEqual(code, 0, out)
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        if touches:
            for n, kind in enumerate(("plan", "code"), 2):
                self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review(kind, head, n=n))[0], 0)
        _status, status_out = r.h("review", "ABC-1", "status")
        if "\nsecurity " in f"\n{status_out}":
            self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("security", head))[0], 0)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                             "--note", "README.md:1")[0], 0)
        (r.run_dir / "handoff.md").write_text(HANDOFF)

    def pr(self, section):
        body = self.r.run_dir / "pr-body.md"
        body.write_text(PR_BODY + "\n" + section)
        return self.r.h("pr", "ABC-1", "--title", "t", "--body-file", str(body), raw=True)

    def section(self, undo="revert the PR"):
        code, out = self.r.h("risk", "ABC-1", "--undo", undo)
        self.assertEqual(code, 0, out)
        return out

    def assert_done(self):
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)

    def test_quick_without_areas_is_skim(self):
        self.ready()
        section = self.section()
        self.assertEqual(section, "## Risk\nLane: quick\nReview depth: skim\n"
                                  "Undo: revert the PR\nSize: +3 −0, 2 files\n")
        code, out = self.pr("")
        self.assertEqual(code, 1, out)
        self.assertIn("PR body missing `## Risk`", out)
        code, out = self.pr(section)
        self.assertEqual(code, 0, out)
        self.assert_done()
        card = json.loads((self.r.run_dir / "scorecard.json").read_text())
        self.assertEqual(card["review_depth"], "skim")
        self.assertEqual(card["size"], "Size: +3 −0, 2 files")
        self.assertIs(card["one_way"], False)

    def test_quick_with_an_area_lists_its_files(self):
        self.ready("auth", extra=("login.py",))
        section = self.section()
        self.assertEqual(section, "## Risk\nLane: quick\nRisk area: auth\n"
                                  "Review depth: read the risky files\n"
                                  "Undo: revert the PR\nSize: +4 −0, 3 files\n"
                                  "Sensitive path: login.py\n- login.py\n")
        for bad, named in ((section.replace("Risk area: auth\n", ""), "Risk area: auth"),
                           (section.replace("Lane: quick\n", ""), "Lane: quick"),
                           (section.replace("- login.py\n", ""), "- login.py"),
                           (section.replace("read the risky files", "skim"), "computed line is"),
                           (section + "**Review depth:** skim\n", "computed line is")):
            code, out = self.pr(bad)
            self.assertEqual(code, 1, out)
            self.assertIn(named, out)
        code, out = self.pr(section)
        self.assertEqual(code, 0, out)
        self.assert_done()

    def test_an_area_no_path_speaks_for_lists_every_file(self):
        self.ready("money")
        self.assertIn("- README.md\n- greet.py\n", self.section())

    def test_full_lane_is_read_the_diff_and_done_rereads_the_body(self):
        self.ready(touches="auth")
        section = self.section()
        self.assertIn("Lane: full\nReview depth: read the diff", section)
        code, out = self.pr(section)
        self.assertEqual(code, 0, out)
        self.assert_done()
        state = json.loads(self.r.gh_state.read_text())
        state["body"] = PR_BODY
        self.r.gh_state.write_text(json.dumps(state))
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("PR body missing `## Risk`", out)

    def test_an_escalated_run_is_read_the_diff(self):
        self.ready()
        self.assertEqual(self.r.h("lane", "ABC-1", "--escalate", "wider than planned")[0], 0)
        self.assertIn("Review depth: read the diff", self.section())

    def test_a_sensitive_path_raises_depth_and_leaves_the_lane(self):
        self.ready(extra=("auth/login.py",))
        self.assertIn("lane: quick", self.r.h("state", "ABC-1")[1])
        section = self.section()
        self.assertIn("Review depth: read the risky files", section)
        self.assertIn("Sensitive path: auth/login.py", section)
        self.assertIn("- auth/login.py\n", section)
        code, out = self.pr(section.replace("Sensitive path: auth/login.py\n", ""))
        self.assertEqual(code, 1, out)
        self.assertIn("Sensitive path: auth/login.py", out)
        self.assertEqual(self.pr(section)[0], 0)
        self.assert_done()

    def test_a_config_glob_adds_a_path_and_a_built_in_stays(self):
        cfg = self.r.main / ".harness" / "config.toml"
        cfg.write_text(cfg.read_text() + '\n[review]\nsensitive = ["**/notes/**"]\n')
        self.r.sh("git", "add", ".harness/config.toml")
        self.r.sh("git", "commit", "-q", "-m", "sensitive glob")
        self.r.sh("git", "push", "-q", "origin", "main")
        self.ready(extra=("auth/gate.py", "notes/todo.txt"))
        section = self.section()
        self.assertIn("Sensitive path: auth/gate.py", section)
        self.assertIn("Sensitive path: notes/todo.txt", section)
        self.assertIn("Review depth: read the risky files", section)
        self.assertEqual(self.pr(section)[0], 0)
        self.assert_done()

    def test_a_declared_area_and_a_sensitive_path_list_both_once(self):
        self.ready("auth", extra=("session_store.py", "Dockerfile"))
        section = self.section()
        self.assertIn("Sensitive path: Dockerfile", section)
        self.assertIn("- Dockerfile\n- session_store.py\n", section)
        self.assertEqual(section.count("- Dockerfile"), 1)
        self.assertEqual(section.count("- session_store.py"), 1)
        self.assertEqual(self.pr(section)[0], 0)
        self.assert_done()

    def test_similar_names_are_not_sensitive(self):
        self.ready(extra=("DesignSystem/Colors.swift", "src/assign.ts", "src/author.ts", "HomeViewModel.swift"))
        section = self.section()
        self.assertEqual(section, "## Risk\nLane: quick\nReview depth: skim\n"
                                  "Undo: revert the PR\nSize: +7 −0, 6 files\n")
        self.assertEqual(self.pr(section)[0], 0)
        self.assert_done()

    def test_a_deleted_or_renamed_sensitive_file_counts_under_its_old_path(self):
        r = self.r
        (r.main / "auth").mkdir()
        (r.main / "auth" / "token.py").write_text("x = 1\n")
        (r.main / "login.py").write_text("y = 1\n")
        r.sh("git", "add", "auth/token.py", "login.py")
        r.sh("git", "commit", "-q", "-m", "seed sensitive")
        r.sh("git", "push", "-q", "origin", "main")
        self.start()
        (r.root / "auth" / "token.py").unlink()
        r.commit("auth/token.py")
        r.sh("git", "-C", str(r.root), "mv", "login.py", "plain.py")
        r.sh("git", "-C", str(r.root), "commit", "-q", "-m", "rename")
        head = r.sh("git", "-C", str(r.root), "rev-parse", "HEAD")
        (r.run_dir / "intent.md").write_text(f"Risk areas: none\n{INTENT}")
        self.assertEqual(r.h("lane", "ABC-1")[0], 0)
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                             "--note", "README.md:1")[0], 0)
        (r.run_dir / "handoff.md").write_text(HANDOFF)
        section = self.section()
        self.assertIn("Sensitive path: auth/token.py", section)
        self.assertIn("Sensitive path: login.py", section)

    def test_a_full_run_names_the_path_and_still_reads_the_diff(self):
        self.ready(touches="auth", extra=("Dockerfile",))
        section = self.section()
        self.assertIn("Lane: full\n", section)
        self.assertIn("Review depth: read the diff", section)
        self.assertIn("Sensitive path: Dockerfile", section)
        self.assertNotIn("\n- Dockerfile", section)

    def test_the_scorecard_keeps_sensitive_paths_after_the_worktree_is_gone(self):
        self.ready(extra=("auth/login.py", "auth/a,b.py"))
        self.assertEqual(self.pr(self.section())[0], 0)
        self.assert_done()
        self.r.sh("git", "-C", str(self.r.main), "worktree", "remove", "--force", str(self.r.root))
        code, out = self.r.h("scorecard", "ABC-1")
        self.assertEqual(code, 0, out)
        card = json.loads(out)
        self.assertEqual(card["sensitive_paths"], ["auth/a,b.py", "auth/login.py"])
        self.assertEqual(card["review_depth"], "read the risky files")
        self.assertIs(card["one_way"], False)

    def test_doctor_warns_when_a_sensitive_glob_matches_nothing(self):
        self.start()
        cfg = self.r.main / ".harness" / "config.toml"
        cfg.write_text(cfg.read_text() + '\n[review]\nsensitive = ["no/such/**"]\n')
        _code, out = self.r.h("doctor")
        self.assertIn("WARN sensitive — glob matches no file: no/such/**", out)

    def test_steps_stay_skim_and_a_wrong_undo_line_is_refused(self):
        self.ready()
        section = self.section("revert the PR, then restore the backup")
        self.assertIn("Undo: revert the PR, then restore the backup\n", section)
        self.assertIn("Review depth: skim\n", section)
        code, out = self.pr(section.replace("restore the backup", "do something else"))
        self.assertEqual(code, 1, out)
        self.assertIn("computed line is `Undo: revert the PR, then restore the backup`", out)

    def test_one_way_reads_the_diff_and_the_scorecard_records_it(self):
        self.ready()
        section = self.section("one-way — the column is dropped")
        self.assertIn("Lane: quick\n", section)
        self.assertIn("Review depth: read the diff\n", section)
        self.assertIn("Undo: one-way — the column is dropped\n", section)
        self.assertEqual(self.pr(section)[0], 0)
        self.assert_done()
        card = json.loads((self.r.run_dir / "scorecard.json").read_text())
        self.assertIs(card["one_way"], True)
        self.assertEqual(card["review_depth"], "read the diff")

    def test_an_empty_undo_or_a_bare_one_way_is_refused(self):
        self.ready()
        for text in ("", "one-way", "one-way —"):
            code, out = self.r.h("risk", "ABC-1", "--undo", text)
            self.assertEqual(code, 2, out)

    def test_over_a_thousand_counted_lines_reads_the_diff_and_done_asks_why(self):
        r = self.r
        self.start()
        r.write("big.py", "x\n" * 1001)
        head = r.commit("big.py")
        (r.run_dir / "intent.md").write_text(f"Risk areas: none\n{INTENT}")
        self.assertEqual(r.h("lane", "ABC-1")[0], 0)
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass",
                             "--note", "README.md:1")[0], 0)
        (r.run_dir / "handoff.md").write_text(HANDOFF)
        section = self.section()
        self.assertIn("Lane: quick\n", section)
        self.assertIn("Review depth: read the diff\n", section)
        self.assertIn("Size: +1004 −0, 3 files\n", section)
        self.assertEqual(self.pr(section)[0], 0)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("over 1,000 lines", out)
        (r.run_dir / "handoff.md").write_text(
            HANDOFF + "- The PR is over 1,000 lines because the change is one file; it was not split "
            "because the ticket is one function.\n")
        self.assert_done()

    def on_base(self, rel, text):
        (self.r.main / rel).write_text(text)
        self.r.sh("git", "add", rel)
        self.r.sh("git", "commit", "-q", "-m", "attributes")
        self.r.sh("git", "push", "-q", "origin", "main")

    def measured(self, *paths):
        r = self.r
        r.commit(*paths)
        (r.run_dir / "intent.md").write_text(f"Risk areas: none\n{INTENT}")
        self.assertEqual(r.h("lane", "ABC-1")[0], 0)
        section = self.section()
        return section, int(r.h("state", "ABC-1", "--get", "size_counted")[1])

    def test_a_generated_rule_the_run_added_lowers_nothing_and_is_named(self):
        r = self.r
        self.start()
        r.write("logic.py", "x = 1\n" * 1500)
        r.write("small.py", "x = 1\n")
        r.write(".gitattributes", "logic.py linguist-generated\n")
        r.write("pkg/.gitattributes", "*.py linguist-generated=true\n")
        section, counted = self.measured("logic.py", "small.py", ".gitattributes", "pkg/.gitattributes")
        self.assertEqual(counted, 1506)
        self.assertIn("Size rule not used: .gitattributes: logic.py linguist-generated\n", section)
        self.assertIn("Size rule not used: pkg/.gitattributes: *.py linguist-generated=true\n", section)
        self.assertIn("Review depth: read the diff\n", section)
        code, out = self.pr(section.replace("Size rule not used: .gitattributes", "Note: .gitattributes"))
        self.assertEqual(code, 1, out)
        self.assertIn("missing the line `Size rule not used: .gitattributes", out)

    def test_an_added_rule_reads_the_diff_even_on_a_small_change(self):
        self.start()
        self.r.write(".gitattributes", "greet.py linguist-generated=true\n")
        section, counted = self.measured(".gitattributes")
        self.assertEqual(counted, 4)
        self.assertIn("Review depth: read the diff\n", section)

    def test_rules_outside_the_commit_lower_nothing(self):
        r = self.r
        self.start()
        r.write("logic.py", "x = 1\n" * 1500)
        (r.main / ".git" / "info").mkdir(exist_ok=True)
        (r.main / ".git" / "info" / "attributes").write_text("*.py linguist-generated=true -diff\n")
        section, counted = self.measured("logic.py")
        self.assertEqual(counted, 1503)
        self.assertIn("Size: +1503 ", section)

    def test_text_marked_binary_by_the_run_is_counted_and_named(self):
        r = self.r
        self.start()
        r.write("logic.py", "x = 1\n" * 1500)
        (r.root / "shot.png").write_bytes(b"\x89PNG\0\n\n\n")
        r.write(".gitattributes", "*.py binary\n*.png binary\n")
        section, counted = self.measured("logic.py", "shot.png", ".gitattributes")
        self.assertEqual(counted, 1505)
        self.assertIn("Size rule not used: logic.py is text, marked as binary\n", section)
        self.assertNotIn("shot.png is text", section)

    def test_a_rule_the_base_holds_still_counts_and_removing_it_changes_nothing(self):
        self.on_base(".gitattributes", "*.gen linguist-generated\n*.svg -diff\n")
        r = self.r
        self.start()
        r.write("a.gen", "x\n" * 1500)
        r.write("a.svg", "<g/>\n" * 1500)
        section, counted = self.measured("a.gen", "a.svg")
        self.assertEqual(counted, 3)
        self.assertIn("Review depth: skim\n", section)
        self.assertNotIn("Size rule", section)

    def test_a_nested_dockerfile_is_sensitive(self):
        self.ready(extra=("services/api/Dockerfile", "deploy/web.Dockerfile", "a/b/Dockerfile.prod"))
        section = self.section()
        for path in ("services/api/Dockerfile", "deploy/web.Dockerfile", "a/b/Dockerfile.prod"):
            self.assertIn(f"Sensitive path: {path}\n", section)
        self.assertIn("Review depth: read the risky files\n", section)

    def test_a_large_lock_file_and_generated_file_stay_under_the_limit(self):
        self.on_base(".gitattributes", "generated.swift linguist-generated=true\n")
        r = self.r
        self.start()
        r.write("package-lock.json", "{\n" + ("  \"x\": 1,\n" * 2000) + "}\n")
        r.write("generated.swift", "var x = 1\n" * 1500)
        head = r.commit("package-lock.json", "generated.swift")
        (r.run_dir / "intent.md").write_text(f"Risk areas: none\n{INTENT}")
        self.assertEqual(r.h("lane", "ABC-1")[0], 0)
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        section = self.section()
        self.assertIn("Review depth: skim\n", section)
        self.assertIn("Size: +3505 −0, 4 files\n", section)


if __name__ == "__main__":
    unittest.main()

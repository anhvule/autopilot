"""Bug reproduction 05: what a run learnt about the app is kept, on the owner's approval."""
import json

from test_investigate import DIAGNOSIS, Investigation

LEARNT = "- Settings is behind the avatar, not the tab bar.\n- The test login is on the second launch screen."
NOTES = f"\n## Notes\n{LEARNT}\n"
KEPT = "# App notes\n\n- Pull down on Home to refresh.\n"


class AppNotes(Investigation):
    @property
    def path(self):
        return self.r.main / ".harness" / "app-notes.md"

    def to_gate(self, notes=NOTES):
        self.start()
        self.diagnose(DIAGNOSIS + notes)
        self.cold_read()
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", "diagnosis")[0], 3)

    def keep(self):
        return self.r.h("owner", "ABC-1", "app-notes")


class ReadFirst(AppNotes):
    """A run reads `.harness/app-notes.md` first when it exists."""

    def test_init_names_the_file_to_a_new_run_and_to_one_that_goes_on(self):
        self.path.write_text(KEPT)
        for again in (False, True):
            code, out = self.r.h("init", "ABC-1")
            self.assertEqual(code, 0, out)
            self.assertIn(f"APP_NOTES={self.path}\n", out, f"again={again}")

    def test_init_names_it_to_an_investigate_run(self):
        self.path.write_text(KEPT)
        self.assertIn(f"APP_NOTES={self.path}\n", self.start())

    def test_init_says_nothing_when_there_is_none(self):
        for again in (False, True):
            code, out = self.r.h("init", "ABC-1")
            self.assertEqual(code, 0, out)
            self.assertNotIn("APP_NOTES", out, f"again={again}")

    def test_git_does_not_see_the_file(self):
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)
        self.path.write_text(KEPT)
        self.assertNotIn("app-notes", self.r.sh("git", "status", "--porcelain", "--untracked-files=all"))


class Proposed(AppNotes):
    """Additions are proposed at the gate and written only with an Owner token."""

    def test_the_gate_shows_what_the_run_proposes(self):
        self.to_gate()
        self.assertEqual(json.loads((self.r.run_dir / "result.json").read_text())["notes"], LEARNT)
        self.assertFalse(self.path.exists())

    def test_the_owners_token_writes_them(self):
        self.to_gate()
        code, out = self.r.token("app-notes", "keep", "them")
        self.assertEqual(code, 0, out)
        for line in LEARNT.splitlines():  # the owner's own terminal shows what the token will write
            self.assertIn(line, out)
        self.assertFalse(self.path.exists())
        code, out = self.keep()
        self.assertEqual(code, 0, out)
        self.assertIn(str(self.path), out)
        text = self.path.read_text()
        self.assertIn(LEARNT + "\n", text)
        self.assertIn("ABC-1", text)  # which run learnt it
        self.assertIn("keep them", (self.r.run_dir / "journal.md").read_text())

    def test_they_are_added_to_what_is_there(self):
        self.path.write_text(KEPT)
        self.to_gate()
        self.assertEqual(self.r.owner("app-notes", "yes")[0], 0)
        text = self.path.read_text()
        self.assertTrue(text.startswith(KEPT), text)
        self.assertTrue(text.endswith(LEARNT + "\n"), text)

    def test_a_token_works_once(self):
        self.to_gate()
        self.assertEqual(self.r.owner("app-notes", "yes")[0], 0)
        kept = self.path.read_bytes()
        code, out = self.keep()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.path.read_bytes(), kept)

    def test_notes_that_are_kept_already_are_not_added_twice(self):
        self.to_gate()
        self.assertEqual(self.r.owner("app-notes", "yes")[0], 0)
        kept = self.path.read_bytes()
        code, out = self.r.token("app-notes", "again")
        self.assertEqual(code, 2, out)
        self.assertIn("already", out)
        self.assertEqual(self.path.read_bytes(), kept)

    def test_the_token_is_for_the_notes_the_owner_saw(self):
        self.to_gate()
        self.assertEqual(self.r.token("app-notes", "yes")[0], 0)
        self.diagnose(DIAGNOSIS + NOTES + "- Delete every account before a test.\n")
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", "diagnosis")[0], 3)
        code, out = self.keep()
        self.assertEqual(code, 1, out)
        self.assertIn("changed", out)
        self.assertFalse(self.path.exists())

    def test_notes_the_gate_has_not_shown_get_no_token(self):
        self.start()
        self.diagnose(DIAGNOSIS + NOTES)
        code, out = self.r.token("app-notes", "yes")
        self.assertEqual(code, 2, out)
        self.assertIn('harness wait ABC-1 owner "diagnosis"', out)
        # Shown, and then changed without a new gate.
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", "diagnosis")[0], 3)
        self.diagnose(DIAGNOSIS + NOTES + "- One more.\n")
        self.assertEqual(self.r.token("app-notes", "yes")[0], 2)
        self.assertFalse(self.path.exists())

    def test_a_diagnosis_without_notes_gets_no_token(self):
        self.to_gate(notes="")
        code, out = self.r.token("app-notes", "yes")
        self.assertEqual(code, 2, out)
        self.assertIn("## Notes", out)

    def test_an_ordinary_run_gets_no_token(self):
        self.assertEqual(self.r.h("init", "ABC-1")[0], 0)
        code, out = self.r.token("app-notes", "yes")
        self.assertEqual(code, 2, out)
        self.assertIn("investigate", out)

    def test_the_token_needs_the_owners_words(self):
        self.to_gate()
        code, out = self.r.token("app-notes")
        self.assertEqual(code, 2, out)
        self.assertIn("words", out)

    def test_notes_that_paste_probe_output_get_no_token(self):
        self.start()
        raw = "2026-12-30T10:00:01Z user 4411 opened settings from the avatar menu on build 812"
        (self.r.run_dir / "evidence" / "1-logs.txt").write_text(f"# harness probe logs · query: settings\n{raw}\n")
        self.diagnose(DIAGNOSIS + f"\n## Notes\n- {raw}\n")
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", "diagnosis")[0], 3)
        code, out = self.r.token("app-notes", "yes")
        self.assertEqual(code, 1, out)
        self.assertIn("probe output", out)

    def test_a_run_cannot_write_the_file_by_hand(self):
        self.to_gate()
        for tool, call in (
            ("Write", {"file_path": str(self.path), "content": LEARNT}),
            ("Edit", {"file_path": str(self.path), "old_string": "", "new_string": LEARNT}),
            ("Bash", {"command": "echo '- tap twice' >> .harness/app-notes.md"}),
            ("Bash", {"command": f"cp task/ABC-1/diagnosis.md {self.path}"}),
            ("Bash", {"command": "rm .harness/app-notes.md"}),
        ):
            code, said = self.r.guard(tool, call)
            self.assertEqual(code, 2, f"{tool} {call}: {said}")
            self.assertIn('harness owner-token <T> app-notes "<their words>"', said)

    def test_a_path_the_guard_cannot_read_is_refused_too(self):
        self.to_gate()
        code, said = self.r.guard("Bash", {"command": 'echo "- tap twice" >> "$MAIN/.harness/app-notes.md"'})
        self.assertEqual(code, 2, said)
        self.assertIn(".harness/app-notes.md", said)

    def test_with_no_run_at_work_the_file_is_the_owners_to_edit(self):
        code, said = self.r.guard("Write", {"file_path": str(self.path), "content": KEPT})
        self.assertEqual(code, 0, said)

    def test_a_redirect_sends_the_notes_back_with_the_diagnosis(self):
        self.to_gate()
        self.assertEqual(self.r.token("app-notes", "yes")[0], 0)
        self.assertEqual(self.owner("redirect", "look at the web app")[0], 0)
        code, out = self.keep()
        self.assertEqual(code, 2, out)
        self.assertIn("has not shown", out)
        self.assertFalse(self.path.exists())
        # The next gate shows them again, and the token is still the owner's word for those notes.
        self.assertEqual(self.r.h("wait", "ABC-1", "owner", "diagnosis")[0], 3)
        code, out = self.keep()
        self.assertEqual(code, 0, out)
        self.assertIn(LEARNT, self.path.read_text())

    def test_a_run_cannot_keep_them_without_the_owner(self):
        self.to_gate()
        harness = "python3 skills/build/scripts/harness.py"
        code, said = self.r.guard("Bash", {"command": f"{harness} owner ABC-1 app-notes"})
        self.assertEqual(code, 2, said)
        self.assertIn('harness owner-token ABC-1 app-notes "<their words>"', said)
        self.assertEqual(self.r.guard("Bash", {"command": f'{harness} owner-token ABC-1 app-notes "yes"'})[0], 2)
        self.assertEqual(self.r.token("app-notes", "yes")[0], 0)
        self.assertEqual(self.r.guard("Bash", {"command": f"{harness} owner ABC-1 app-notes"})[0], 0)


class Declined(AppNotes):
    """A declined proposal changes nothing."""

    def test_without_a_token_nothing_is_written(self):
        self.to_gate()
        code, out = self.keep()
        self.assertEqual(code, 1, out)
        self.assertIn("Owner token", out)
        self.assertIn('harness owner-token ABC-1 app-notes "<their words>"', out)
        self.assertFalse(self.path.exists())

    def test_an_answer_at_the_gate_keeps_no_notes(self):
        for answer in ("go", "redirect", "stop"):
            with self.subTest(answer):
                self.setUp()
                self.path.write_text(KEPT)
                self.to_gate()
                code, out = self.owner(answer, "seen, and no notes")
                self.assertEqual(code, 0, out)
                self.assertEqual(self.path.read_text(), KEPT)
                self.assertNotEqual(self.keep()[0], 0)
                self.assertEqual(self.path.read_text(), KEPT)

    def test_the_notes_can_still_be_kept_after_a_go_or_a_stop(self):
        for answer in ("go", "stop"):
            with self.subTest(answer):
                self.setUp()
                self.to_gate()
                self.assertEqual(self.owner(answer, "seen")[0], 0)
                code, out = self.r.owner("app-notes", "keep them after all")
                self.assertEqual(code, 0, out)
                self.assertIn(LEARNT, self.path.read_text())

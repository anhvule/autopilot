import json
import subprocess
import sys
import unittest
from pathlib import Path

from support import PLUGIN

TRIGGER = PLUGIN / "skills" / "build" / "scripts" / "trigger.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "tickets"


def check(name, ticket="ABC-7", owner="u-owner"):
    p = subprocess.run([sys.executable, str(TRIGGER), "check", ticket, "--from", str(FIXTURES / f"{name}.json"),
                        "--owner", owner], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


class OwnersEdit(unittest.TestCase):
    def test_ready_ticket_with_an_owner_edit_passes_and_prints_routing(self):
        code, out = check("ready")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.strip(), "OK ABC-7 repo=backend-b mc=new-checkout")

    def test_owner_edit_after_a_teammate_edit_passes(self):
        self.assertEqual(check("owner-edited-last")[0], 0)

    def test_each_refusal_has_its_own_reason(self):
        for name, reason in [("teammate-edited", "last-edit-not-owner"), ("no-marker", "no-ready-marker"),
                             ("held", "marker-is-hold"), ("assigned-to-mate", "not-assigned-to-owner"),
                             ("completed", "ticket-closed"), ("no-history", "no-edit-history")]:
            code, out = check(name)
            self.assertEqual(code, 1, name)
            self.assertIn(f"[{reason}]", out, name)

    def test_the_owner_is_whoever_is_named_not_the_assignee(self):
        self.assertEqual(check("ready", owner="u-mate")[0], 1)

    def test_a_fixture_for_another_ticket_is_a_usage_error(self):
        self.assertEqual(check("ready", ticket="ABC-8")[0], 2)

    def test_its_help_names_the_account_that_jira_gives(self):
        p = subprocess.run([sys.executable, str(TRIGGER), "check", "--help"], capture_output=True, text=True)
        self.assertIn("owner's Jira account id", p.stdout)

    def test_only_a_notes_block_counts(self):
        from importlib import util
        spec = util.spec_from_file_location("trigger", TRIGGER)
        m = util.module_from_spec(spec)
        spec.loader.exec_module(m)
        self.assertEqual(m.parse_notes("- agent: ready\n"), {})
        self.assertEqual(m.parse_notes("x\nOwner's notes\n- agent: retry\n\nmore prose\n- agent: ready"),
                         {"agent": "retry"})


class InvestigateMarker(unittest.TestCase):
    """`- kind: investigate` in the Owner's notes (bug-reproduction 06)."""
    BODY = json.loads((FIXTURES / "ready.json").read_text())

    def setUp(self):
        from importlib import util
        spec = util.spec_from_file_location("trigger", TRIGGER)
        self.m = util.module_from_spec(spec)
        spec.loader.exec_module(self.m)

    def ticket(self, *lines, **more):
        return {**self.BODY, "description": self.BODY["description"] + "".join(f"{line}\n" for line in lines), **more}

    def check(self, *lines, **more):
        ok, reason, notes = self.m.check(self.ticket(*lines, **more), "u-owner", files=False)
        return ok, reason, self.m.investigates(notes)

    def test_a_ready_ticket_with_the_marker_passes_and_is_marked(self):
        self.assertEqual(self.check("- kind: investigate"), (True, "ok", True))
        self.assertEqual(self.check("- kind: investigate   # Roci wrote this"), (True, "ok", True))
        self.assertEqual(self.check("* Kind : investigate"), (True, "ok", True))

    def test_a_ticket_without_it_is_not_marked(self):
        self.assertEqual(self.check(), (True, "ok", False))
        self.assertFalse(self.m.investigates({}))

    def test_only_the_last_notes_block_marks_it(self):
        old = "Owner's notes\n- agent: ready\n- kind: investigate\n\n"
        ticket = self.ticket()
        ticket["description"] = old + ticket["description"]
        ok, reason, notes = self.m.check(ticket, "u-owner", files=False)
        self.assertEqual((ok, reason, self.m.investigates(notes)), (True, "ok", False))

    def test_a_kind_it_does_not_know_is_refused_and_never_an_ordinary_build(self):
        """A marker that is misspelt must not send an Incident to an unattended build."""
        for value in ("investigat", "Investigate", "bug", "investigate now"):
            with self.subTest(value):
                self.assertEqual(self.check(f"- kind: {value}")[:2], (False, f"kind-is-{value}"))

    def test_it_is_the_owners_word_as_the_ready_marker_is(self):
        mate = [*self.BODY["description_history"], {"at": "2026-11-11T09:00:00Z", "editor": "u-mate"}]
        self.assertEqual(self.check("- kind: investigate", description_history=mate)[:2], (False, "last-edit-not-owner"))
        self.assertEqual(self.check(description_history=mate)[:2], (False, "last-edit-not-owner"))
        self.assertEqual(self.check("- kind: bug", description_history=mate)[:2], (False, "last-edit-not-owner"))

    def test_the_command_prints_it_with_the_routing(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "marked.json").write_text(json.dumps(self.ticket("- kind: investigate")))
            p = subprocess.run([sys.executable, str(TRIGGER), "check", "ABC-7", "--from", str(Path(tmp) / "marked.json"),
                                "--owner", "u-owner"], capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "OK ABC-7 repo=backend-b mc=new-checkout kind=investigate"))

    def test_its_docstring_says_what_the_marker_is(self):
        self.assertIn("- kind: investigate", self.m.__doc__)


if __name__ == "__main__":
    unittest.main()

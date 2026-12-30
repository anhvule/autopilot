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


if __name__ == "__main__":
    unittest.main()

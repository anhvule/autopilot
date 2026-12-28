"""Code and output use the terms of CONTEXT.md. A word retired there does not come back."""
import re
import unittest

from support import PLUGIN

CODE = sorted(path for folder in ("skills", "hooks", "autopilot", "tower") for path in (PLUGIN / folder).rglob("*.py"))


def lines_with(pattern: str, paths) -> list[str]:
    return [f"{path.relative_to(PLUGIN)}:{n}: {line.strip()}" for path in paths
            for n, line in enumerate(path.read_text().splitlines(), 1) if re.search(pattern, line, re.IGNORECASE)]


class Vocabulary(unittest.TestCase):
    def test_a_learned_rule_is_a_review_check(self):
        """The one exception is the name an older Scorecard has for the key."""
        found = [line for line in lines_with("lesson", CODE) if "RENAMED_KEYS = " not in line]
        self.assertEqual(found, [])

    def test_a_build_is_named_by_its_fingerprint(self):
        self.assertEqual(lines_with(r"build[ _-]?id\b", CODE), [])

    def test_tower_has_no_verdict(self):
        """A Verdict is what a Diagnosis concludes. Tower sends the Needs-you text of a handoff."""
        self.assertEqual(lines_with("verdict", sorted((PLUGIN / "tower").rglob("*.py"))), [])

    def test_the_two_long_commands_stay_split(self):
        """Each names its parts, so a new rule has a place of its own."""
        for path, command, parts in (
                ("harness.py", "cmd_review", ("review_record", "review_resolve", "review_status")),
                ("bootstrap.py", "cmd_doctor", ("core_checks", "hub_warning", "plugin_warning"))):
            text = (PLUGIN / "skills" / "build" / "scripts" / path).read_text()
            body = re.search(rf"^def {command}\(.*?(?=^\S)", text, re.MULTILINE | re.DOTALL).group(0)
            self.assertLess(len(body.splitlines()), 40, command)
            for part in parts:
                self.assertIn(part, body)

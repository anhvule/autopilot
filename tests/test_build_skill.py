"""The build skill stays short: what every run needs, and a pointer to the rest."""
import re
import unittest

from support import PLUGIN

SKILL = PLUGIN / "skills" / "build" / "SKILL.md"
REFERENCES = SKILL.parent / "references"
BUDGET = 2000  # words. Every run reads all of them.


def links(path) -> set[str]:
    return {target.split("/")[-1] for target in re.findall(r"\]\(((?:references/)?[\w-]+\.md)\)", path.read_text())}


class BuildSkill(unittest.TestCase):
    def test_it_is_under_its_word_budget(self):
        words = len(SKILL.read_text().split())
        self.assertLess(words, BUDGET, "move what only some runs need to references/, and point to it")

    def test_every_reference_is_reached_from_the_skill(self):
        self.assertEqual(links(SKILL), {path.name for path in REFERENCES.glob("*.md")})

    def test_every_link_in_a_reference_works(self):
        for path in REFERENCES.glob("*.md"):
            self.assertEqual({name for name in links(path) if not (REFERENCES / name).is_file()}, set(), path.name)

    def test_the_rules_of_every_run_are_in_the_skill_itself(self):
        text = SKILL.read_text()
        limits, route = text.split("## Hard limits", 1)[1].split("## Route", 1)
        self.assertEqual(re.findall(r"(?m)^(\d+)\. \*\*", limits), [str(n) for n in range(1, 16)])
        self.assertEqual(re.findall(r"(?m)^(\d+)\. \*\*", route), [str(n) for n in range(1, 10)])
        for command in ("init", "lane", "intent", "clarify", "checks", "review", "prove", "verify-index", "risk", "pr", "done"):
            self.assertIn(f"harness {command} <T>", route, command)
        self.assertIn("Never run it yourself", limits)  # the owner's token

    def test_a_moved_rule_is_where_its_pointer_says(self):
        for name, rules in {
            "investigate.md": ("harness diagnosis <T> check", "harness forward-port <T>", "--reproduction", "--good <ref>", "## Culprit", "max_probes"),
            "start.md": ("--take-over", "--no-reality-check", "autopilot ticket", "no Lane decided"),
            "reviews.md": ("harness:security-reviewer", "another-round", "Cold start", "leaves a gap"),
            "proving.md": ("BUILD_FAIL", "FLAKY", "--companion", "harness owner <T> waive", "RUN-ATTESTED"),
            "deliver.md": ("Over that limit", "harness verify", "RETRO DUE"),
            "owner.md": ("within 15 minutes", "harness wait <T> clear", "UNAPPROVED", "## Touches"),
            "after-pr.md": ("harness rc accept", "device-result", "verification.json", "--answered"),
        }.items():
            text = (REFERENCES / name).read_text()
            for rule in rules:
                self.assertIn(rule, text, name)


if __name__ == "__main__":
    unittest.main()

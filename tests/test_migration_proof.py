"""JAC-6 gap closure 18: a run that touches migration needs an automated upgrade proof."""
import unittest

from support import Repo

PASSING = "python3 -c \"print('Ran 1 tests')\""
UPGRADE = PASSING + " upgrade"
REASON = "no copy of the old store to upgrade from"
GATE = "migration upgrade proof"


def intent(second: str) -> str:
    return f"""\
# ABC-1 intent

Risk areas: none

## Acceptance
- A1 [unit] greet() returns "hi"
- A2 [{second}] An old store opens after the upgrade
"""


class MigrationProof(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        self.ok("init", "abc-1")
        self.ok("lane", "ABC-1", "--touches", "migration")

    def ok(self, *args):
        code, out = self.r.h(*args)
        self.assertEqual(code, 0, out)
        return out

    def plan(self, second: str):
        (self.r.run_dir / "intent.md").write_text(intent(second))

    def gate(self) -> str:
        """The gate's lines from `done`: its PASS/FAIL line and any problems under it."""
        code, out = self.r.h("done", "ABC-1")
        lines = out.splitlines()
        start = next(i for i, line in enumerate(lines) if line.endswith(GATE))
        block = [lines[start]]
        for line in lines[start + 1:]:
            if not line.startswith("     - "):
                break
            block.append(line)
        if block[0].startswith("FAIL"):
            self.assertEqual(code, 1, out)
        return "\n".join(block)

    def test_no_tagged_item_is_refused(self):
        self.plan("unit")
        got = self.gate()
        self.assertIn(f"FAIL {GATE}", got)
        self.assertIn("[unit, migration]", got)

    def test_a_run_without_migration_needs_no_tag(self):
        self.ok("lane", "ABC-1", "--touches", "auth")
        self.plan("unit")
        self.assertEqual(self.gate(), f"PASS {GATE}")

    def test_escalating_keeps_the_declared_migration(self):
        self.ok("lane", "ABC-1", "--escalate", "more files than planned")
        self.plan("unit")
        self.assertIn(f"FAIL {GATE}", self.gate())

    def test_migration_declared_while_escalating_counts(self):
        self.ok("lane", "ABC-1", "--touches", "auth")
        self.ok("lane", "ABC-1", "--touches", "migration", "--escalate", "the store changes too")
        self.plan("unit")
        self.assertIn(f"FAIL {GATE}", self.gate())

    def test_a_passing_unit_or_e2e_proof_passes(self):
        for method in ("unit", "e2e"):
            with self.subTest(method):
                self.plan(f"{method}, migration")
                self.ok("prove", "ABC-1", "A2", "--method", method, "--cmd", f"{UPGRADE} {method}")
                self.assertEqual(self.gate(), f"PASS {GATE}")

    def test_a_tagged_item_with_no_proof_is_refused(self):
        self.plan("unit, migration")
        self.assertIn("A2", self.gate())

    def test_a_static_proof_is_refused(self):
        self.r.write("store.py", "VERSION = 2\n")
        self.r.commit("store.py")
        self.plan("static, migration")
        self.ok("prove", "ABC-1", "A2", "--method", "static", "--result", "pass", "--note", "store.py:1")
        got = self.gate()
        self.assertIn(f"FAIL {GATE}", got)
        self.assertIn("static", got)

    def test_a_hand_check_in_the_simulator_is_refused(self):
        self.plan("sim, migration")
        shot = self.r.run_dir / "verify" / "upgrade.txt"
        shot.write_text("opened the old store by hand\n")
        self.ok("prove", "ABC-1", "A2", "--method", "sim", "--result", "pass", "--evidence", str(shot))
        self.assertIn(f"FAIL {GATE}", self.gate())

    def test_not_verified_with_a_reason_passes_and_the_handoff_carries_it(self):
        self.plan("unit, migration")
        self.ok("prove", "ABC-1", "A2", "--method", "unit", "--result", "not-verified", "--note", REASON)
        self.assertEqual(self.gate(), f"PASS {GATE}")

        handoff = self.r.run_dir / "handoff.md"
        text = "# ABC-1 handoff\n\n## Needs you\nNothing needs you from this run. It is claimed done, not yet verified.\n\n## Decided for you\n"
        handoff.write_text(text + "- A2 is not verified.\n")
        code, out = self.r.h("handoff-check", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn(REASON, out)

        handoff.write_text(text + f"- A2 is not verified: {REASON}.\n")
        self.ok("handoff-check", "ABC-1")


if __name__ == "__main__":
    unittest.main()

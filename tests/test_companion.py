"""JAC-6 gap closure 06: a device item keeps a separate e2e companion."""
import json
import unittest

from support import CONTRACT, PLUGIN, Repo

DEVICE_INTENT = """\
# ABC-1 intent

Risk areas: none

## Acceptance
- A1 [unit] greet() returns "hi"
- A2 [device] Adding an expense updates the total
"""

PR_BODY = """\
## What
The total follows the expense.

## Proof
- A1 unit — test passes
- A2 device — not verified: needs a phone

## Notes
None.
"""

HANDOFF = """\
# ABC-1 handoff

## Needs you
- [device] A2: on a phone, add 12.50 and read the total. Takes about 2 min.

## Decided for you
- The companion covers the same flow in the simulator.
"""

PASSING = "python3 -c \"print('Ran 1 tests')\""
# A companion needs its own command: A1's would be refused for A2.
COMPANION = PASSING + " companion"
FAILING = "python3 -c \"import sys; print('Ran 1 tests'); sys.exit(1)\""


def proof_rows(r):
    path = r.run_dir / "verify" / "proofs.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


class DeviceCompanion(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)
        code, out = self.r.h("init", "abc-1")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.r.h("lane", "ABC-1")[0], 0)
        (self.r.run_dir / "intent.md").write_text(DEVICE_INTENT)

    def prove_open(self):
        code, out = self.r.h(
            "prove", "ABC-1", "A2", "--method", "device",
            "--result", "not-verified", "--note", "needs a phone")
        self.assertEqual(code, 0, out)
        return out

    def record_exemption(self, reason="needs the camera"):
        head = self.r.sh("git", "-C", str(self.r.root), "rev-parse", "HEAD")
        path = self.r.run_dir / "reports" / "plan-exempt.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "kind": "plan",
            "head": head,
            "findings": [],
            "exemptions": [{"item": "A2", "reason": reason}],
        }))
        return self.r.h("review", "ABC-1", "record", "--file", str(path))

    def ready_for_done(self):
        """Every done gate except the device companion."""
        r = self.r
        r.write("greet.py", 'def greet():\n    return "hi"\n')
        head = r.commit("greet.py")
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING)[0], 0)
        self.prove_open()
        (r.run_dir / "pr-body.md").write_text(PR_BODY)
        code, out = r.h("pr", "ABC-1", "--title", "ABC-1: total",
                        "--body-file", str(r.run_dir / "pr-body.md"))
        self.assertEqual(code, 0, out)
        (r.run_dir / "handoff.md").write_text(HANDOFF)
        return head

    def test_companion_row_stays_beside_the_device_result(self):
        r = self.r
        self.prove_open()
        code, out = r.h("prove", "ABC-1", "A2", "--method", "e2e", "--companion", "--cmd", COMPANION)
        self.assertEqual(code, 0, out)
        self.assertIn("PROOF A2 companion pass [e2e]", out)

        rows = proof_rows(r)
        device = [row for row in rows if row["item"] == "A2" and not row.get("companion")]
        companion = [row for row in rows if row["item"] == "A2" and row.get("companion")]
        self.assertEqual(len(device), 1)
        self.assertEqual(device[0]["result"], "not-verified")
        self.assertEqual(device[0]["method"], "device")
        self.assertEqual(len(companion), 1)
        self.assertEqual(companion[0]["method"], "e2e")
        self.assertEqual(companion[0]["result"], "pass")
        self.assertIn("-companion-", companion[0]["evidence"])
        self.assertEqual(device[0]["evidence"], "")

        code, out = r.h("verify-index", "ABC-1")
        a2 = next(line for line in out.splitlines() if line.startswith("| A2 "))
        self.assertIn("not verified", a2)
        self.assertIn("device", a2)
        self.assertNotIn("| PASS |", a2)
        self.assertIn("companion pass", a2)

    def test_a_passing_companion_does_not_waive_a_risk_item(self):
        r = Repo(contract=CONTRACT.replace(
            "## Open\nnone\n",
            '## Waivers\n\n## Open\nnone\n'))
        self.addCleanup(r.close)
        self.assertEqual(r.h("init", "abc-1")[0], 0)
        (r.run_dir / "intent.md").write_text("""\
# ABC-1 intent

Risk areas: auth

## Acceptance
- A1 [unit] greet() returns "hi"
- A2 [device, risk:auth] Sign-in works on a phone
""")
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "device",
                             "--result", "not-verified", "--note", "no phone")[0], 0)
        code, out = r.h("prove", "ABC-1", "A2", "--method", "e2e", "--companion", "--cmd", COMPANION)
        self.assertEqual(code, 0, out)
        code, out = r.h("verify-index", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("A2: a risk item not verified needs an owner waiver", out)

    def test_a_device_pass_needs_evidence(self):
        code, out = self.r.h("prove", "ABC-1", "A2", "--method", "device", "--result", "pass")
        self.assertEqual(code, 1, out)
        self.assertIn("evidence", out)
        self.assertFalse((self.r.run_dir / "verify" / "proofs.jsonl").exists())

    def test_e2e_without_companion_does_not_relabel_a_device_item(self):
        code, out = self.r.h("prove", "ABC-1", "A2", "--method", "e2e", "--cmd", COMPANION)
        self.assertEqual(code, 1, out)
        self.assertIn("relabel", out)
        self.assertFalse((self.r.run_dir / "verify" / "proofs.jsonl").exists())

    def test_companion_is_only_an_e2e_command_on_a_device_item(self):
        r = self.r
        code, out = r.h("prove", "ABC-1", "A1", "--method", "e2e", "--companion", "--cmd", PASSING)
        self.assertEqual(code, 1, out)
        self.assertIn("device", out)
        code, out = r.h("prove", "ABC-1", "A2", "--method", "device", "--companion",
                        "--result", "not-verified", "--note", "needs a phone")
        self.assertEqual(code, 2, out)
        self.assertIn("e2e", out)
        code, out = r.h("prove", "ABC-1", "A2", "--method", "e2e", "--companion",
                        "--result", "pass")
        self.assertEqual(code, 2, out)
        self.assertIn("--cmd", out)
        self.assertFalse((r.run_dir / "verify" / "proofs.jsonl").exists())

    def test_done_refuses_a_not_verified_device_item_without_companion_or_exemption(self):
        self.ready_for_done()
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL device companion", out)
        self.assertIn("A2", out)
        self.assertIn("companion", out)
        self.assertIn("NOT DONE", out)

    def test_done_passes_with_a_passing_companion(self):
        self.ready_for_done()
        code, out = self.r.h("prove", "ABC-1", "A2", "--method", "e2e", "--companion", "--cmd", COMPANION)
        self.assertEqual(code, 0, out)
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS device companion", out)
        self.assertIn("DONE ABC-1", out)
        card = json.loads((self.r.run_dir / "scorecard.json").read_text())
        self.assertEqual(card["items"], 2)
        self.assertEqual(card["proven"], 1)
        self.assertEqual(card["not_verified"], 1)

    def test_a_failing_companion_does_not_satisfy_done(self):
        self.ready_for_done()
        code, out = self.r.h("prove", "ABC-1", "A2", "--method", "e2e", "--companion", "--cmd", FAILING)
        self.assertEqual(code, 1, out)
        self.assertIn("PROOF A2 companion fail [e2e]", out)
        rows = [row for row in proof_rows(self.r) if row.get("companion")]
        self.assertEqual(rows[-1]["result"], "fail")
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL device companion", out)

    def test_a_later_companion_failure_replaces_an_earlier_pass(self):
        self.ready_for_done()
        self.assertEqual(
            self.r.h("prove", "ABC-1", "A2", "--method", "e2e", "--companion", "--cmd", COMPANION)[0], 0)
        self.assertEqual(
            self.r.h("prove", "ABC-1", "A2", "--method", "e2e", "--companion", "--cmd", FAILING)[0], 1)
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL device companion", out)

    def test_done_passes_with_a_recorded_exemption(self):
        self.ready_for_done()
        code, out = self.record_exemption("  needs the camera  ")
        self.assertEqual(code, 0, out)
        self.assertIn("EXEMPT A2: needs the camera", out)
        saved = json.loads((self.r.run_dir / "reports" / "reviews.json").read_text())
        plan = next(review for review in saved if review["kind"] == "plan")
        self.assertEqual(plan["exemptions"], [{"item": "A2", "reason": "needs the camera"}])
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS device companion", out)

    def test_a_later_plan_review_can_drop_the_exemption(self):
        r = self.r
        self.ready_for_done()
        self.assertEqual(self.record_exemption("needs the camera")[0], 0)
        head = r.sh("git", "-C", str(r.root), "rev-parse", "HEAD")
        path = r.run_dir / "reports" / "plan-again.json"
        path.write_text(json.dumps({"kind": "plan", "head": head, "findings": []}))
        code, out = r.h("review", "ABC-1", "record", "--file", str(path))
        self.assertEqual(code, 0, out)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL device companion", out)

    def test_a_blank_exemption_writes_nothing(self):
        code, out = self.record_exemption("   ")
        self.assertEqual(code, 2, out)
        self.assertIn("reason", out)
        self.assertFalse((self.r.run_dir / "reports" / "reviews.json").exists())

    def test_exemption_must_name_a_device_item_on_a_plan_review(self):
        r = self.r
        head = r.sh("git", "-C", str(r.root), "rev-parse", "HEAD")
        path = r.run_dir / "reports" / "bad.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "kind": "plan", "head": head, "findings": [],
            "exemptions": [{"item": "A1", "reason": "unit tests already cover it"}],
        }))
        code, out = r.h("review", "ABC-1", "record", "--file", str(path))
        self.assertEqual(code, 2, out)
        self.assertIn("device", out)

        path.write_text(json.dumps({
            "kind": "plan", "head": head, "findings": [],
            "exemptions": [{"item": "A9", "reason": "needs the camera"}],
        }))
        code, out = r.h("review", "ABC-1", "record", "--file", str(path))
        self.assertEqual(code, 2, out)
        self.assertIn("A9", out)

        path.write_text(json.dumps({
            "kind": "fresh", "head": head, "findings": [],
            "exemptions": [{"item": "A2", "reason": "needs the camera"}],
        }))
        code, out = r.h("review", "ABC-1", "record", "--file", str(path))
        self.assertEqual(code, 2, out)
        self.assertIn("plan", out)
        self.assertFalse((r.run_dir / "reports" / "reviews.json").exists())

    def test_a_companion_from_an_older_build_does_not_count(self):
        r = self.r
        self.ready_for_done()
        self.assertEqual(r.h("prove", "ABC-1", "A2", "--method", "e2e", "--companion", "--cmd", COMPANION)[0], 0)
        first = r.sh("git", "-C", str(r.root), "rev-parse", "HEAD")
        r.write("greet.py", 'def greet():\n    return "hello"\n')
        head = r.commit("greet.py")
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head, n=2, start=first))[0], 0)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING)[0], 0)
        self.prove_open()
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL device companion", out)

    def test_docs_state_the_companion_rule_and_the_isolation_pattern(self):
        reviewer = (PLUGIN / "agents" / "plan-reviewer.md").read_text()
        self.assertIn("device", reviewer)
        self.assertIn("P2", reviewer)
        self.assertIn("e2e", reviewer)
        self.assertIn("companion", reviewer)
        self.assertIn("XCUITest", reviewer)
        self.assertIn("exemptions", reviewer)
        self.assertIn("camera", reviewer)
        self.assertIn("Omit `exemptions` only when no device item needs one", reviewer)

        ios = (PLUGIN / "skills" / "build" / "references" / "ios.md").read_text()
        self.assertIn("test-without-building", ios)
        self.assertIn("-only-testing:", ios)
        self.assertIn("e2e", ios)
        self.assertIn("--companion", ios)
        self.assertIn("exploring screens", ios)
        self.assertIn("DEBUG-only", ios)
        self.assertIn("in-memory", ios)
        self.assertIn("-AppleLocale", ios)

        glossary = (PLUGIN / "CONTEXT.md").read_text()
        self.assertIn("**Companion proof**:", glossary)
        companion = glossary.split("**Companion proof**:", 1)[1].split("**", 1)[0]
        self.assertIn("device", companion)
        self.assertIn("e2e", companion)
        self.assertIn("not verified", companion)
        self.assertIn("simulator", companion)

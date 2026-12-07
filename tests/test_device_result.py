"""JAC-6 gap closure 13: the owner's device result updates the PR and the grade."""
import json
import unittest

import test_companion as tc
from test_companion import COMPANION


class DeviceResult(unittest.TestCase):
    setUp = tc.DeviceCompanion.setUp
    prove_open = tc.DeviceCompanion.prove_open
    ready_for_done = tc.DeviceCompanion.ready_for_done

    def deliver(self):
        self.ready_for_done()
        self.assertEqual(self.r.h("prove", "ABC-1", "A2", "--method", "e2e", "--companion", "--cmd", COMPANION)[0], 0)
        code, out = self.r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        return out

    def pr_body(self):
        return json.loads(self.r.gh_state.read_text())["body"]

    def test_done_says_the_device_result_is_owed(self):
        out = self.deliver()
        self.assertIn("OWED device result", out)
        self.assertIn("A2", out)

    def test_pass_updates_the_pr_proof_line(self):
        r = self.r
        self.deliver()
        code, out = r.h("owner", "ABC-1", "device-result", "A2", "pass", "--note", "total reads 12.50")
        self.assertEqual(code, 0, out)
        self.assertIn("PR UPDATED", out)
        line = next(l for l in self.pr_body().splitlines() if l.startswith("- A2 "))
        self.assertIn("PASS", line)
        self.assertIn("total reads 12.50", line)
        self.assertIn("- A1 unit", self.pr_body())
        rows = [json.loads(l) for l in (r.run_dir / "device-results.jsonl").read_text().splitlines()]
        self.assertEqual([(x["item"], x["result"]) for x in rows], [("A2", "pass")])
        # kept apart from the proofs and the companion
        self.assertFalse(any(p.get("result") == "pass" and p["method"] == "device"
                             for p in map(json.loads, (r.run_dir / "verify" / "proofs.jsonl").read_text().splitlines())))
        card = json.loads((r.run_dir / "scorecard.json").read_text())
        self.assertEqual(card["grade"], "A")
        self.assertEqual(r.h("task-status")[1].strip(), "no delivered run owes a device result")

    def test_fail_records_a_change_request_and_regrades(self):
        r = self.r
        self.deliver()
        code, out = r.h("owner", "ABC-1", "device-result", "A2", "fail", "--note", "total stays 0")
        self.assertEqual(code, 0, out)
        self.assertIn("grade now C", out)
        events = [json.loads(l) for l in (r.run_dir / "owner-events.jsonl").read_text().splitlines()]
        self.assertEqual([e["kind"] for e in events], ["change-request"])
        self.assertIn("A2", events[0]["text"])
        self.assertIn("FAIL", next(l for l in self.pr_body().splitlines() if l.startswith("- A2 ")))

    def test_fail_needs_a_note(self):
        self.deliver()
        code, out = self.r.h("owner", "ABC-1", "device-result", "A2", "fail")
        self.assertEqual(code, 2, out)
        self.assertFalse((self.r.run_dir / "device-results.jsonl").exists())

    def test_a_non_device_item_is_refused(self):
        self.deliver()
        code, out = self.r.h("owner", "ABC-1", "device-result", "A1", "pass", "--note", "x")
        self.assertEqual(code, 2, out)
        self.assertIn("device item", out)
        code, out = self.r.h("owner", "ABC-1", "device-result", "A9", "pass", "--note", "x")
        self.assertEqual(code, 2, out)
        self.assertFalse((self.r.run_dir / "device-results.jsonl").exists())

    def test_task_status_lists_a_run_that_owes_a_result(self):
        self.deliver()
        code, out = self.r.h("task-status")
        self.assertEqual(code, 0, out)
        self.assertIn("ABC-1", out)
        self.assertIn("owes a device result: A2", out)

    def test_note_is_only_for_device_result(self):
        self.deliver()
        code, out = self.r.h("owner", "ABC-1", "correction", "x", "--layer", "review", "--note", "y")
        self.assertEqual(code, 2, out)


if __name__ == "__main__":
    unittest.main()

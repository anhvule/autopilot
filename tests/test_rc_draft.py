"""JAC-6 gap closure 17: a review-layer change request drafts a review check the owner accepts or rejects."""
import unittest

import test_companion as tc
import test_device_result as td

NOTE = "the amount hint says to type cents, and following it records 100x"


class RcDraft(unittest.TestCase):
    setUp = tc.DeviceCompanion.setUp
    prove_open = tc.DeviceCompanion.prove_open
    ready_for_done = tc.DeviceCompanion.ready_for_done
    deliver = td.DeviceResult.deliver

    def checks(self):
        return (self.r.main / ".harness" / "review-checks.md").read_text()

    @property
    def draft(self):
        return self.r.run_dir / "reports" / "rc-draft.md"

    def h(self, *args, code=0):
        got, out = self.r.h(*args)
        self.assertEqual(got, code, out)
        return out

    def request(self, text=NOTE, layer="review"):
        self.h("owner", "ABC-1", "change-request", text, "--layer", layer)

    def test_done_writes_and_prints_a_draft_without_adding_it(self):
        self.deliver()
        before = self.checks()
        self.request()
        out = self.h("done", "ABC-1")
        text = self.draft.read_text()
        self.assertIn("Trigger:", text)
        self.assertIn("Check:", text)
        self.assertIn(NOTE, text)
        self.assertIn(text.strip(), out)
        self.assertEqual(self.checks(), before)

    def test_accept_appends_the_next_number_and_keeps_the_rest(self):
        self.deliver()
        before = self.checks()
        self.request()
        self.h("done", "ABC-1")
        # the owner may sharpen the draft before accepting it
        self.draft.write_text(self.draft.read_text().replace(
            next(l for l in self.draft.read_text().splitlines() if l.startswith("Trigger:")),
            "Trigger: copy that tells users how to type a value."))
        self.assertIn("RC-2", self.h("rc", "accept", "ABC-1"))
        after = self.checks()
        self.assertTrue(after.startswith(before), after)
        added = after[len(before):]
        self.assertIn("### RC-2", added)
        self.assertIn("Trigger: copy that tells users how to type a value.", added)
        self.assertIn("Check:", added)
        self.assertFalse(self.draft.exists())
        # the owner's own edit does not trip the main-checkout guard, and nothing is drafted twice
        out = self.h("done", "ABC-1")
        self.assertNotIn("RC DRAFT", out)
        self.assertFalse(self.draft.exists())
        self.h("rc", "accept", "ABC-1", code=2)
        self.assertEqual(self.checks(), after)

    def test_reject_journals_the_reason(self):
        self.deliver()
        before = self.checks()
        self.request()
        self.h("done", "ABC-1")
        self.h("rc", "reject", "ABC-1", code=2)  # needs a reason
        self.h("rc", "reject", "ABC-1", "--reason", "a one-off wording slip")
        self.assertIn("a one-off wording slip", (self.r.run_dir / "journal.md").read_text())
        self.assertEqual(self.checks(), before)
        self.h("done", "ABC-1")
        self.assertFalse(self.draft.exists())

    def test_each_request_gets_its_own_draft(self):
        self.deliver()
        self.request("first problem")
        self.request("second problem")
        self.h("done", "ABC-1")
        self.assertIn("first problem", self.draft.read_text())
        self.h("rc", "reject", "ABC-1", "--reason", "no")
        self.h("done", "ABC-1")
        self.assertIn("second problem", self.draft.read_text())

    def test_no_review_layer_request_no_draft(self):
        self.deliver()
        self.request(layer="plan")
        self.h("owner", "ABC-1", "change-request", "no layer given")
        self.h("owner", "ABC-1", "correction", "renamed it", "--layer", "review")
        out = self.h("done", "ABC-1")
        self.assertNotIn("RC DRAFT", out)
        self.assertFalse(self.draft.exists())
        self.h("rc", "accept", "ABC-1", code=2)

    def test_a_failed_device_result_with_the_review_layer_drafts(self):
        self.deliver()
        self.h("owner", "ABC-1", "device-result", "A2", "fail", "--note", "total stays 0", "--layer", "review")
        self.h("done", "ABC-1")
        self.assertIn("total stays 0", self.draft.read_text())


if __name__ == "__main__":
    unittest.main()

"""A Run cap never lowers the bar: a run near its cap is asked for the same Proofs and reviews as one that has just begun,
also after it was warned (run-cap-and-day-ceiling, "What must not change")."""
import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

from support import PLUGIN

import test_standing as standing  # as modules: a test class imported by name would run here again
import test_verifier_reviews as reviews

sys.path.insert(0, str(PLUGIN / "autopilot"))
import autopilot as ap  # noqa: E402

CAP = 1_000_000
SHARES = (10, 99)  # percent of the cap


class Deps(standing.Deps):
    used = 0

    def run_tokens(self, path, ticket): return self.used


class SameBar(reviews.Claimed):
    """`self.r` is the repo of a run that Autopilot drives, on a real harness and a real Verifier."""

    def under_autopilot(self):
        env = mock.patch.dict(os.environ, self.r.env, clear=True)
        env.start()
        self.addCleanup(env.stop)
        ap.home().mkdir(parents=True, exist_ok=True)
        (ap.home() / "config.toml").write_text(
            f'owner = "me"\n[repos.ios]\npath = "{self.r.main}"\nprefix = "ABC"\ntoken_cap = {CAP}\nhours_cap = 0\n')
        (ap.home() / "ledger.json").write_text(json.dumps({"tickets": {"ABC-1": {
            "repo": "ios", "status": "running", "detail": "ABC-1 running", "claimed_at": 0}}}))
        self._deps = Deps(self)

    def at(self, share):
        """A pass finds that the run has used this much of its cap, and stops nothing. Near the cap it has warned it."""
        self._deps.used = CAP * share // 100
        with contextlib.redirect_stdout(io.StringIO()):
            ap.Pass(ap.load_config(), ap.Ledger(ap.home() / "ledger.json"), self._deps).run()
        [found] = standing.shown()["tickets"]
        self.assertEqual((found["status"], found["usage"]["tokens"], found["cap"]["tokens"]), ("running", self._deps.used, CAP))
        if share >= 70:
            self.assertEqual((found.get("warned"), len(self._deps.terminal.sent)), (True, 1))

    def same(self, *command):
        """What the harness answers is the same, to the letter, at each share of the cap. Gives (exit, output)."""
        answers = []
        for share in SHARES:
            self.at(share)
            answers.append(self.r.h(*command))
        self.assertEqual(answers[0], answers[1])
        return answers[0]

    def test_done_asks_for_the_same_proofs_and_reviews(self):
        self.under_autopilot()
        head = self.start()
        for lane, missing in (("quick", ("fresh",)), ("full", ("fresh", "code"))):
            with self.subTest(lane):
                self.r.force_state(lane=lane)
                code, out = self.same("done", "ABC-1")
                self.assertEqual(code, 1, out)
                for asked in ("A1", "A2", "no full `checks` run", "no draft PR", *missing):
                    self.assertIn(asked, out)
                self.same("review", "ABC-1", "status")
        self.r.force_state(lane="quick")
        self.assertEqual(self.r.h("checks", "ABC-1")[0], 0)
        for kind, gone in (("fresh", 0), ("code", 1)):  # with one review there, the other is still asked for
            self.r.force_state(lane="full")
            self.assertEqual(self.r.h("review", "ABC-1", "record", "--file", self.r.review(kind, head, n=gone + 1))[0], 0)
            self.same("done", "ABC-1")

    def test_the_claim_and_the_verifiers_reviews_are_the_same(self):
        seen = []
        for share in SHARES:
            self.setUp()
            self.under_autopilot()
            head = self.start()
            self.at(share)
            self.deliver(head)
            code, out = self.r.h("done", "ABC-1")
            self.assertEqual(code, 0, out)
            self.r.force_state(lane="full")
            self.held_elsewhere()
            self.passes()
            gates = [line for line in out.splitlines() if line.startswith("PASS")]
            self.assertTrue(gates, out)
            seen.append((gates, sorted((call["kind"], str(call.get("TRIGGERS"))) for call in self.calls()),
                         [row["kind"] for row in self.record()["reviews"]]))
        self.assertEqual(seen[0], seen[1])
        self.assertEqual([kind for kind, _ in seen[0][1]], ["code", "fresh"])


if __name__ == "__main__":
    unittest.main()

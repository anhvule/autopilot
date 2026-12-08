"""Incident investigation 09: a culprit PR from a harness run is recorded as an Escape against that run."""
import json
import sys
import unittest

from support import PLUGIN
from test_investigate import DIAGNOSIS, Investigation

sys.path.insert(0, str(PLUGIN / "skills" / "build" / "scripts"))
import harness  # noqa: E402

PR = "https://github.com/acme/repo/pull/7"


def naming(culprit=PR, layer="review"):
    extra = f"Culprit: {culprit}\n" + (f"Missed by: {layer}\n" if layer else "")
    return DIAGNOSIS.replace("Verdict: fix\n", "Verdict: fix\n" + extra)


class Culprit(Investigation):
    def past_run(self, key="ABC-0", archived=True, pr=PR, **extra):
        d = self.r.main / "task" / ("_archive" if archived else "") / key
        d.mkdir(parents=True)
        harness.write_flat(d / "state.yaml", {
            "ticket": key, "status": "cleaned" if archived else "delivered", "pr": pr,
            "branch": f"harness/{key.lower()}", "started": "2026-01-01T10:00:00+00:00",
            "delivered": "2026-01-01T12:00:00+00:00", "harness_version": "0.7.0", **extra})
        return d

    def gate(self, text=None, answer="go"):
        self.start()
        with (self.r.run_dir / "inputs.md").open("a") as f:
            f.write("The greeting is shouted in production.\n")
        self.diagnose(text or naming())
        self.cold_read()
        code, out = self.owner(answer)
        self.assertEqual(code, 0, out)
        return out

    def events(self, d):
        path = d / "owner-events.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def card(self, d):
        return json.loads((d / "scorecard.json").read_text())

    def test_the_fix_lands_on_the_cleaned_up_run_with_the_incident_and_layer(self):
        d = self.past_run()
        out = self.gate()
        self.assertIn("ESCAPE recorded on ABC-0", out)
        [event] = self.events(d)
        self.assertEqual((event["kind"], event["layer"], event["incident"]), ("fix", "review", "ABC-1"))
        self.assertIn("The greeting is shouted in production.", event["text"])
        card = self.card(d)
        self.assertEqual((card["grade"], card["owner"]["fix"]), ("C", 1))
        board = self.r.h("scoreboard", "--since-retro")[1]
        self.assertIn("ESCAPE ABC-0 fix missed by review", board)

    def test_a_run_not_yet_cleaned_up_stays_delivered(self):
        d = self.past_run(archived=False)
        self.gate()
        self.assertEqual(len(self.events(d)), 1)
        self.assertEqual(harness.read_flat(d / "state.yaml")["status"], "delivered")

    def test_a_number_or_a_forward_port_pr_names_the_run_too(self):
        for culprit, extra in (("#7", {}), ("https://github.com/acme/repo/pull/8",
                                           {"forward_port_pr": "https://github.com/acme/repo/pull/8"})):
            with self.subTest(culprit=culprit):
                self.setUp()
                d = self.past_run(**extra)
                self.gate(naming(culprit))
                self.assertEqual(len(self.events(d)), 1)

    def test_a_pr_the_run_never_recorded_is_matched_by_its_branch(self):
        d = self.past_run(pr="")
        self.r.gh_state.write_text(json.dumps({"url": PR, "headRefName": "harness/abc-0", "head": "harness/abc-0"}))
        self.gate()
        self.assertEqual(len(self.events(d)), 1)

    def test_an_unmatched_culprit_records_nothing_and_says_so(self):
        d = self.past_run()
        out = self.gate(naming("https://github.com/acme/repo/pull/99"))
        self.assertIn("no harness run", out)
        self.assertEqual(self.events(d), [])

    def test_a_missing_gh_does_not_break_the_gate(self):
        d = self.past_run()
        self.r.env["HARNESS_GH"] = "no-such-gh"
        out = self.gate(naming("https://github.com/acme/repo/pull/99"))
        self.assertIn("no harness run", out)
        self.assertEqual(self.events(d), [])

    def test_it_is_recorded_once_however_often_the_gate_is_passed(self):
        d = self.past_run()
        self.gate()
        self.assertEqual(self.owner("go")[0], 0)
        self.assertEqual(self.owner("redirect", "look again")[0], 0)
        self.assertEqual(self.owner("go")[0], 0)
        self.assertEqual(len(self.events(d)), 1)

    def test_only_go_records(self):
        d = self.past_run()
        self.gate(answer="redirect")
        self.assertEqual(self.owner("stop")[0], 0)
        self.assertEqual(self.events(d), [])

    def test_without_a_layer_it_is_unknown_and_without_a_culprit_nothing_happens(self):
        d = self.past_run()
        self.gate(naming(layer=""))
        self.assertEqual(self.events(d)[0]["layer"], "unknown")
        self.setUp()
        d = self.past_run()
        self.assertNotIn("culprit", self.gate(DIAGNOSIS).lower())
        self.assertEqual(self.events(d), [])

    def test_the_check_refuses_an_unreadable_culprit_or_layer(self):
        self.start()
        for text, words in ((naming("the last release"), "Culprit"), (naming(layer="luck"), "Missed by"),
                            (naming() + "Culprit: #8\n", "Culprit")):
            self.diagnose(text)
            code, out = self.check()
            self.assertEqual(code, 1, out)
            self.assertIn(words, out)

    def test_a_run_an_earlier_retro_covered_comes_back_with_its_escape(self):
        d = self.past_run()
        self.r.h("scorecard", "ABC-0")
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                log = self.r.main / ".harness" / "retro.json"
                before = self.r.h("retro", "size")[1].split()[1]
                record = self.r.main / "task" / "retro-in.json"
                record.write_text(json.dumps({"bytes_before": int(before), "candidates": []}))
                if legacy:  # an entry written before escapes were counted
                    log.write_text(json.dumps([{"at": "2026-02-01T00:00:00+00:00", "runs": ["ABC-0"]}]))
                else:
                    self.assertEqual(self.r.h("retro", "record", "--file", str(record))[0], 0)
                    self.assertNotIn("ABC-0", self.r.h("retro", "status")[1])
                    self.gate()
                self.assertIn("ABC-0", self.r.h("retro", "status")[1])
                self.assertIn("ESCAPE ABC-0", self.r.h("scoreboard", "--since-retro")[1])


if __name__ == "__main__":
    unittest.main()

"""`autopilot ticket` writes a contract; `harness init --contract` copies it (JAC-6 gap closure 09)."""
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from support import CONTRACT, PLUGIN, Repo

sys.path.insert(0, str(PLUGIN / "autopilot"))
import autopilot as ap  # noqa: E402

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "linear" / "fenced-issue.json"
DASH = "\u2014"
CLEAN_FENCED = (
    f"# JAC-6 {DASH} The home screen shows the month total\n\n"
    "## Acceptance\n"
    "- the month total is on the home screen\n"
)


def issue_payload(identifier, title, description):
    return {"data": {"issue": {"identifier": identifier, "title": title, "description": description}}}


class TicketCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        os.environ["HARNESS_HOME"] = self.tmp.name
        os.environ["LINEAR_API_KEY"] = "test-key"
        self.addCleanup(os.environ.pop, "HARNESS_HOME", None)
        self.addCleanup(os.environ.pop, "LINEAR_API_KEY", None)

    def run_ticket(self, *args, payload):
        dest = Path(self.tmp.name) / "contract.md"
        seen = {}

        def open_url(req, timeout=30):
            seen["url"] = req.full_url
            seen["body"] = json.loads(req.data.decode())
            buf = io.BytesIO(json.dumps(payload).encode())

            class Resp:
                def __enter__(self):
                    return buf

                def __exit__(self, *exc):
                    return False

            return Resp()

        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), patch("autopilot.urllib.request.urlopen", open_url):
            try:
                code = ap.main(["ticket", *args, "--contract", str(dest)])
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 1
        return code, out.getvalue(), err.getvalue(), dest, seen

    def test_a_fenced_issue_is_written_clean(self):
        payload = json.loads(FIXTURE.read_text())
        code, out, err, dest, seen = self.run_ticket("jac-6", payload=payload)
        self.assertEqual(code, 0, err)
        self.assertEqual(seen["url"], ap.Linear.URL)
        self.assertEqual(seen["body"]["variables"]["i"], "JAC-6")
        self.assertIn("issue", seen["body"]["query"])
        self.assertEqual(dest.read_text(), CLEAN_FENCED)
        self.assertNotIn("```", dest.read_text())
        self.assertNotIn("`", dest.read_text())
        self.assertNotIn("Owner's notes", dest.read_text())
        self.assertNotIn("## Goal", dest.read_text())
        self.assertEqual(out.strip(), str(dest))

    def test_an_acceptance_section_gets_no_extra_goal(self):
        payload = issue_payload(
            "JAC-6",
            "The home screen shows the month total",
            "## Acceptance\n- the month total is on the home screen\n",
        )
        code, out, err, dest, _seen = self.run_ticket("JAC-6", payload=payload)
        self.assertEqual(code, 0, err)
        self.assertEqual(dest.read_text(), CLEAN_FENCED)
        self.assertNotIn("## Goal", dest.read_text())

    def test_a_description_with_no_headings_becomes_the_goal(self):
        payload = issue_payload(
            "JAC-7",
            "`Show the month total`",
            "```\nThe home screen shows the month total.\n```",
        )
        code, _out, err, dest, _seen = self.run_ticket("JAC-7", payload=payload)
        self.assertEqual(code, 0, err)
        self.assertEqual(
            dest.read_text(),
            f"# JAC-7 {DASH} Show the month total\n\n## Goal\nThe home screen shows the month total.\n",
        )

    def test_backticks_wrapping_the_description_are_removed(self):
        payload = issue_payload("JAC-10", "Month total", "`The home screen shows the month total.`")
        code, _out, err, dest, _seen = self.run_ticket("JAC-10", payload=payload)
        self.assertEqual(code, 0, err)
        self.assertEqual(
            dest.read_text(),
            f"# JAC-10 {DASH} Month total\n\n## Goal\nThe home screen shows the month total.\n",
        )

    def test_separate_fences_at_the_start_and_end_both_stay(self):
        description = "```\nfirst\n```\n\nmiddle\n\n```\nlast\n```\n"
        payload = issue_payload("JAC-6", "Title", description)
        code, _out, err, dest, _seen = self.run_ticket("JAC-6", payload=payload)
        self.assertEqual(code, 0, err)
        self.assertEqual(
            dest.read_text(),
            f"# JAC-6 {DASH} Title\n\n## Goal\n{description}",
        )

    def test_a_longer_fence_around_a_sample_is_removed(self):
        payload = issue_payload("JAC-11", "Sample", "````\n```\nsample\n```\n````\n")
        code, _out, err, dest, _seen = self.run_ticket("JAC-11", payload=payload)
        self.assertEqual(code, 0, err)
        self.assertEqual(
            dest.read_text(),
            f"# JAC-11 {DASH} Sample\n\n## Goal\n```\nsample\n```\n",
        )

    def test_a_fence_inside_the_description_stays(self):
        payload = issue_payload("JAC-8", "Run init", "Run this:\n\n```\nharness init\n```\n")
        code, _out, err, dest, _seen = self.run_ticket("JAC-8", payload=payload)
        self.assertEqual(code, 0, err)
        self.assertEqual(
            dest.read_text(),
            f"# JAC-8 {DASH} Run init\n\n## Goal\nRun this:\n\n```\nharness init\n```\n",
        )

    def test_a_missing_issue_writes_nothing(self):
        code, _out, err, dest, seen = self.run_ticket("jac-9", payload={"data": {"issue": None}})
        self.assertEqual(code, 1, err)
        self.assertIn("JAC-9", err)
        self.assertFalse(dest.exists())
        self.assertEqual(seen["body"]["variables"]["i"], "JAC-9")

    def test_a_network_error_writes_nothing(self):
        dest = Path(self.tmp.name) / "contract.md"

        def open_url(req, timeout=30):
            raise urllib.error.URLError("timed out")

        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), patch("autopilot.urllib.request.urlopen", open_url):
            try:
                code = ap.main(["ticket", "JAC-6", "--contract", str(dest)])
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 1
        self.assertEqual(code, 1, err.getvalue())
        self.assertIn("timed out", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())
        self.assertFalse(dest.exists())

    def test_a_linear_error_writes_nothing(self):
        code, _out, err, dest, _seen = self.run_ticket(
            "JAC-6", payload={"errors": [{"message": "authentication required"}]})
        self.assertEqual(code, 1, err)
        self.assertIn("authentication required", err)
        self.assertFalse(dest.exists())


class InitCopiesContract(unittest.TestCase):
    def setUp(self):
        self.r = Repo()
        self.addCleanup(self.r.close)

    def test_init_records_the_run_copy_and_ignores_a_deleted_source(self):
        body = CONTRACT.replace("Users see a greeting.", "Users see a payment total.")
        src = Path(self.r.tmp.name) / "x.md"
        src.write_text(body)
        code, out = self.r.h("init", "ABC-1", "--contract", str(src))
        self.assertEqual(code, 0, out)
        copied = (self.r.run_dir / "contract.md").resolve()
        state = (self.r.run_dir / "state.yaml").read_text()
        self.assertIn(f"contract: {copied}", state)
        self.assertEqual(copied.read_text(), body)
        self.assertIn(f"CONTRACT={copied}", out)
        self.assertNotIn(str(src.resolve()), state)
        src.unlink()
        self.assertEqual(copied.read_text(), body)
        code, out = self.r.h("state", "ABC-1", "--get", "contract")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.strip(), str(copied))
        code, out = self.r.h("lane", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("LANE full", out)
        self.assertIn("payment", out)

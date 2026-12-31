"""The Verifier decides the test count, `[done] extra` and the adapter's gates again (gate-integrity 24)."""
import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from support import CONFIG, CONTRACT, HARNESS, remembered
from test_verifier import Claimed

sys.path.insert(0, str(HARNESS.parent))
import ci  # noqa: E402
import core  # noqa: E402
import recheck  # noqa: E402
import verification  # noqa: E402
from adapters import api, ios  # noqa: E402

COUNT = "python3 -c \"print(open('suite.txt').read())\""
REMOVAL = "2: the old greeting is gone"
SERVER = """\
import http.server, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        name = {"/openapi.json": "spec.json", "/count": "suite.txt"}.get(self.path)
        self.send_response(200 if name else 404); self.end_headers()
        if name: self.wfile.write(open(name, "rb").read())
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
"""
OK = {"responses": {"200": {"description": "ok"}}}
SPEC = {"openapi": "3.0.0", "info": {"title": "t", "version": "1"},
        "paths": {"/items": {"get": OK, "post": OK}, "/old": {"get": OK}}}


def without(spec, path, method):
    out = json.loads(json.dumps(spec))
    del out["paths"][path][method]
    return json.dumps(out)


class Base(Claimed):
    """A claim by hand: the run's own gates are not what is tested here."""
    files = {"suite.txt": "Ran 5 tests\n"}
    test_cmd = COUNT
    extra = ""

    def setUp(self):
        super().setUp()
        self.configured(CONFIG.replace("{test}", json.dumps(self.test_cmd)) + self.extra)
        self.prepare()

    @remembered
    def configured(self, text):
        (self.r.main / ".harness" / "config.toml").write_text(text)
        self.base_commit("config")

    def prepare(self):
        self.deliver(self.start())
        self.held_elsewhere()
        self.r.force_state(status="claimed-done")

    def base_commit(self, msg):
        self.r.sh("git", "add", "-A", ".harness", "tickets", *self.files)
        self.r.sh("git", "commit", "-q", "--allow-empty", "-m", msg)
        self.r.sh("git", "push", "-q", "origin", "main")

    def passes(self):
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.reclaim()
        return out

    def fails(self, words):
        code, out = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn(words, out)
        self.reclaim()
        return out

    def approve(self, text):
        path = self.home.parent / "approve.md"
        path.write_text(text)
        code, out = self.r.h("approve-contract", "ABC-1", "--file", str(path))
        self.assertEqual(code, 0, out)
        return out

    def gate(self, name):
        return next((row for row in self.record()["gates"] if row["gate"] == name), None)


class TestCount(Base):
    def test_a_deleted_test_fails_whatever_the_run_declares(self):
        self.assertIn("TESTS 5 on the PR head, 5 on the base", self.passes())
        self.push("suite.txt", "Ran 3 tests\n")
        out = self.fails("test count 3 is below base 5")
        self.assertNotIn("approve-contract", out)
        self.assertEqual(self.record()["test_count"], {"head": 3, "base": 5})
        self.assertEqual(self.overstated(), [("tests", "test count")])
        # Every copy a run can write: the main checkout's ticket, the run's contract, and one in the PR.
        text = CONTRACT + f"\n## Removed tests\n- {REMOVAL}\n"
        (self.r.main / "tickets" / "ABC-1.md").write_text(text)
        (self.r.run_dir / "contract.md").write_text(text)
        self.push("tickets/ABC-1.md", text)
        self.assertIn("harness approve-contract ABC-1", self.fails("test count 3 is below base 5"))
        self.assertEqual(self.overstated(), [])  # the run said so, and the owner has not agreed yet

    def test_an_approved_contract_covers_a_drop_and_no_more(self):
        self.push("suite.txt", "Ran 3 tests\n")
        self.approve(CONTRACT + "\n## Removed tests\n- 1: gone\n")
        self.fails("test count 3 is below base 5; declared removal covers 1")
        self.approve(CONTRACT + "\n## Removed tests\n- 2:\n")
        self.fails("test count 3 is below base 5")
        self.approve(CONTRACT + f"\n## Removed tests\n- {REMOVAL}\n")
        self.passes()
        stored = verification.contract_path(self.r.main, "ABC-1")
        stored.write_text(stored.read_text().replace("2: the", "9: the"))
        self.fails("test count 3 is below base 5")

    def test_a_contract_on_the_base_covers_a_drop(self):
        self.push("suite.txt", "Ran 3 tests\n")
        (self.r.main / "tickets" / "ABC-1.md").write_text(CONTRACT + f"\n## Removed tests\n- {REMOVAL}\n")
        self.base_commit("the owner allows it")
        self.passes()

    def test_two_contracts_do_not_add_up(self):
        self.push("suite.txt", "Ran 1 tests\n")
        (self.r.main / "tickets" / "ABC-1.md").write_text(CONTRACT + f"\n## Removed tests\n- {REMOVAL}\n")
        self.base_commit("two")
        self.approve(CONTRACT + "\n## Removed tests\n- 2: the same two, in other words\n")
        self.fails("test count 1 is below base 5; declared removal covers 2")

    def test_a_count_nobody_can_take_fails(self):
        config = self.r.main / ".harness" / "config.toml"
        text = config.read_text()
        config.write_text(text.replace('"Ran (', '"Counted ('))
        self.base_commit("another regex")
        self.fails("0 tests ran")
        self.assertEqual(self.overstated(), [])  # a check that did not run shows nothing false
        config.write_text("\n".join(line for line in text.splitlines() if not line.startswith("tests_ran_regex")) + "\n")
        self.base_commit("no regex")
        self.fails("the tests cannot be counted: the base's config needs")


class UncountedBase(Base):
    files = {"suite.txt": "nothing ran\n"}

    def prepare(self):
        self.start()
        self.held_elsewhere()
        self.push("suite.txt", "Ran 3 tests\n")
        self.gh_pr()

    def gh_pr(self, body=""):
        self.r.gh_state.write_text(json.dumps({"url": "https://x/1", "state": "OPEN", "isDraft": True, "base": "main",
                                               "head": "harness/abc-1", "body": body}))
        self.r.force_state(status="claimed-done", pr="https://x/1")

    def test_a_base_that_cannot_be_counted_is_not_zero(self):
        self.fails("the tests cannot be counted on the base (")
        self.assertEqual(self.overstated(), [])
        self.assertEqual(self.record()["test_count"], {"head": 3, "base": None})


class BaseThatNeverRuns(UncountedBase):
    test_a_base_that_cannot_be_counted_is_not_zero = None

    def test_a_base_that_twice_ran_no_test_is_said_in_plain_words(self):
        self.fails("the command did not run on the base, tried twice: 0 tests ran")
        [said] = [line for line in self.record()["problems"] if "did not run on the base" in line]
        log = Path(said.rsplit(" → ", 1)[1])
        self.assertEqual(log.read_text().strip(), "nothing ran")
        self.assertEqual(len(list(log.parent.glob("test-base*.log"))), 2)  # what each try printed is kept


class BaseCountInCI(unittest.TestCase):
    def test_ci_does_not_show_what_the_base_printed(self):
        ev = recheck.Evidence("ABC-1", "", "f" * 40, "", [])
        config = {"commands": {"test": "x", "tests_ran_regex": "y"}}
        row, problems = recheck.count(config, ev, {"tests_ran": 3}, {
            "exit": 1, "base_count": None, "did_not_run": "error: token hunter2", "log": "/x/test-base.log"})
        self.assertIn("hunter2", problems[0])
        shown = io.StringIO()
        with contextlib.redirect_stdout(shown):
            ci.show({"checks": [], "proofs": [], "test_count": row, "extra": [], "gates": []}, problems)
        self.assertIn("the command did not run on the base", shown.getvalue())
        self.assertNotIn("hunter2", shown.getvalue())


class BaseThatRunsOnTheSecondTry(UncountedBase):
    """The first run of the base's tests in a worktree prints nothing: what live trial 1 saw once (row 29)."""
    files = {"suite.txt": "later\n", "count.py": (
        "import pathlib\n"
        "said, ran = pathlib.Path('suite.txt').read_text(), pathlib.Path('ran.txt')\n"
        "print('Ran 3 tests' if ran.exists() else 'nothing ran') if said == 'later\\n' else print(said)\n"
        "ran.write_text('x')\n")}
    test_cmd = "python3 count.py"

    test_a_base_that_cannot_be_counted_is_not_zero = None

    def test_the_base_is_counted_again(self):
        _, out = self.verify()
        self.assertEqual(self.record()["test_count"], {"head": 3, "base": 3}, out)
        self.assertNotIn("cannot be counted", out)


class DoneExtra(Base):
    extra = '\n[done]\nextra = ["test ! -e broken", "true"]\n'

    def test_a_failing_command_fails_with_a_forged_claim(self):
        self.passes()
        self.assertEqual([row["result"] for row in self.record()["extra"]], ["PASS", "PASS"])
        self.push("broken")
        checks = self.r.run_dir / "verify" / "checks.json"
        checks.write_text(json.dumps({**json.loads(checks.read_text()), "ok": True}))
        easy = self.r.main / ".harness" / "config.toml"
        easy.write_text(easy.read_text().replace("test ! -e broken", "true"))
        self.fails("[done] extra `test ! -e broken` exited 1 on the PR head")
        self.assertEqual(self.overstated(), [("extra", "test ! -e broken")])


class ApproveContract(Base):
    def test_a_run_cannot_approve_and_the_owner_sees_what_changed(self):
        self.r.env["CLAUDECODE"] = "1"
        code, out = self.r.h("approve-contract", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("the run cannot approve its own contract", out)
        self.assertEqual(verification.approved_contract(self.r.main, "ABC-1"), "")
        del self.r.env["CLAUDECODE"]
        code, out = self.r.h("approve-contract", "abc-1")  # the run's own contract by default
        self.assertEqual(code, 0, out)
        self.assertIn("+Users see a greeting.", out)
        self.assertEqual(verification.approved_contract(self.r.main, "ABC-1"), CONTRACT)
        self.assertIn("APPROVED already", self.r.h("approve-contract", "ABC-1")[1])
        out = self.approve(CONTRACT + f"\n## Removed tests\n- {REMOVAL}\n")
        self.assertIn(f"+- {REMOVAL}", out)
        self.assertNotIn("+Users see a greeting.", out)
        out = self.approve(CONTRACT + f"\n## Removed tests\n- {REMOVAL}\x1b[2K\x1b[1A\n")
        self.assertIn(f"+- {REMOVAL}\\x1b[2K", out)
        self.assertNotIn("\x1b", out)
        self.assertEqual(self.r.h("approve-contract", "../ABC-1", "--file", "README.md")[0], 2)
        # Before the run exists.
        self.assertEqual(self.r.h("approve-contract", "XYZ-9", "--file", "README.md")[0], 0)
        self.assertEqual(self.r.h("approve-contract", "XYZ-8")[0], 2)

    def test_one_tickets_copy_is_not_anothers_and_not_a_verification(self):
        self.approve(CONTRACT)
        text = verification.contract_path(self.r.main, "ABC-1").read_text()
        other = verification.contract_path(self.r.main, "ABC-2")
        other.write_text(text)
        self.assertEqual(verification.approved_contract(self.r.main, "ABC-2"), "")
        record = verification.record_path(self.r.main, "ABC-1", "a" * 40)
        record.parent.mkdir(parents=True)
        record.write_text(text)
        self.assertIsNone(verification.load(self.r.main, "ABC-1", "a" * 40))
        self.passes()
        verified = verification.record_path(self.r.main, "ABC-1", self.head()).read_text()
        verification.contract_path(self.r.main, "ABC-1").write_text(verified)
        self.assertEqual(verification.approved_contract(self.r.main, "ABC-1"), "")

    def test_done_says_what_nobody_has_approved(self):
        run_contract = self.r.main / "tickets" / "ABC-1.md"
        run_contract.write_text(CONTRACT + f"\n## Removed tests\n- {REMOVAL}\n")
        handoff = self.r.run_dir / "handoff.md"
        handoff.write_text(handoff.read_text() + f"- {REMOVAL}\n")
        self.assertEqual(self.r.h("tripwire", "ABC-1", "snapshot")[0], 0)
        self.assertIn(f"UNAPPROVED {REMOVAL}", self.r.h("done", "ABC-1")[1])
        self.approve(run_contract.read_text())
        self.assertNotIn("UNAPPROVED", self.r.h("done", "ABC-1")[1])


class Api(UncountedBase):
    """A repo whose test command and OpenAPI document both come from its server."""
    files = {"suite.txt": "Ran 5 tests\n", "serve.py": SERVER, "spec.json": json.dumps(SPEC)}
    test_cmd = "curl -fsS http://127.0.0.1:{port}/count"
    extra = f'\n[adapter]\nname = "api"\n\n[api]\nserver = "{sys.executable} serve.py {{port}}"\nopenapi = "/openapi.json"\n'

    def prepare(self):
        self.start()
        (self.r.run_dir / "intent.md").write_text("# ABC-1 intent\n\n## Acceptance\n- A1 [static] README says demo\n")
        self.assertEqual(self.r.h("prove", "ABC-1", "A1", "--method", "static", "--result", "pass",
                                  "--note", "README.md:1")[0], 0)
        self.held_elsewhere()
        self.r.sh("git", "-C", str(self.r.root), "push", "-q", "origin", "HEAD")
        self.gh_pr("## Proof\n- A1 static — README line\n")

    def forge_diff(self):
        out = self.r.run_dir / "verify" / "contract"
        out.mkdir(parents=True, exist_ok=True)
        (out / "breaking.txt").write_text("")
        (out / "build.txt").write_text(self.r.sh("git", "-C", str(self.r.root), "rev-parse", "HEAD^{tree}") + "\n")

    test_a_base_that_cannot_be_counted_is_not_zero = None

    def test_a_check_on_port_runs_against_the_verifiers_servers(self):
        self.assertIn("TESTS 5 on the PR head, 5 on the base", self.passes())
        self.assertEqual(self.gate("contract diff")["result"], "PASS")
        self.assertNotIn("ABC-1-verify", (self.r.main / ".harness" / "ports.ledger").read_text())
        self.push("suite.txt", "Ran 4 tests\n")
        self.fails("test count 4 is below base 5")

    def test_a_forged_contract_diff_fails(self):
        self.push("spec.json", without(SPEC, "/items", "post"))
        self.forge_diff()
        out = self.fails("contract diff: undeclared breaking change: removed POST /items")
        self.assertIn("FAIL contract diff", out)
        self.assertEqual(self.overstated(), [("gate", "contract diff")])
        breaks = CONTRACT + "\n## Breaking changes\n- removed POST /items\n"
        (self.r.main / "tickets" / "ABC-1.md").write_text(breaks)
        self.assertIn("approve-contract", self.fails("undeclared breaking change: removed POST /items"))
        self.assertEqual(self.overstated(), [])
        self.approve(breaks)
        self.passes()

    def test_a_server_that_does_not_start_on_either_tree_fails(self):
        self.push("serve.py", "raise SystemExit('gone')\n")
        out = self.fails("its server did not start on the PR head")
        self.assertIn("FAIL contract diff", out)
        self.assertEqual(self.overstated(), [])

    def test_only_what_breaks_the_released_api_counts(self):
        config = self.r.main / ".harness" / "config.toml"
        (self.r.main / "released.json").write_text(without(SPEC, "/old", "get"))
        config.write_text(config.read_text() + 'contract_base = "./released.json"\n')
        self.r.sh("git", "add", "released.json")
        self.base_commit("released")
        self.r.sh("git", "-C", str(self.r.root), "merge", "-q", "main", "-m", "merge")
        self.push("spec.json", without(SPEC, "/old", "get"))
        self.passes()
        # A run can edit the main checkout's copy, which is not the one that is read.
        (self.r.main / "released.json").write_text("{}")
        self.push("spec.json", without(SPEC, "/items", "post"))
        self.fails("undeclared breaking change: removed POST /items")


class DroppedDocument(Api):
    """The document is the only sign of a contract, so deleting it must not switch the gate off."""
    files = {**Api.files, "openapi.json": json.dumps(SPEC)}
    extra = Api.extra.replace('openapi = "/openapi.json"\n', "")
    test_a_check_on_port_runs_against_the_verifiers_servers = None
    test_a_forged_contract_diff_fails = None
    test_a_server_that_does_not_start_on_either_tree_fails = None
    test_only_what_breaks_the_released_api_counts = None

    def test_deleting_it_does_not_hide_a_break(self):
        self.r.sh("git", "-C", str(self.r.root), "rm", "-q", "openapi.json")
        self.push("spec.json", without(SPEC, "/items", "post"))
        self.fails("undeclared breaking change: removed POST /items")


class HealthPath(Api):
    """No OpenAPI: the Verifier's servers are ready on `[api] health`, and there is no contract to diff."""
    files = {**Api.files, "serve.py": SERVER.replace("/openapi.json", "/health")}
    extra = Api.extra.replace('openapi = "/openapi.json"', 'health = "/health"')
    test_a_check_on_port_runs_against_the_verifiers_servers = None
    test_a_forged_contract_diff_fails = None
    test_a_server_that_does_not_start_on_either_tree_fails = None
    test_only_what_breaks_the_released_api_counts = None

    def test_its_servers_start_and_the_diff_is_skipped(self):
        self.assertIn("TESTS 5 on the PR head, 5 on the base", self.passes())
        self.assertIsNone(self.gate("contract diff"))


class Ios(UncountedBase):
    files = {"suite.txt": "Ran 5 tests\n"}
    test_cmd = "curl -fsS http://127.0.0.1:{mock_port}/count"
    extra = '\n[adapter]\nname = "ios"\n'
    test_a_base_that_cannot_be_counted_is_not_zero = None

    def prepare(self):
        self.packed()
        Api.prepare(self)

    @remembered
    def packed(self):
        self.pack("low", "Ran 5 tests")
        self.base_commit("pack")

    def pack(self, name, said):
        folder = self.r.main / ".harness" / "mock" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "routes.json").write_text(json.dumps({"GET /count": {"status": 200, "body": {"said": said}}}))

    def test_a_check_on_mock_port_and_the_gates(self):
        # A pack the PR adds does not change which one the base's command means.
        self.push(".harness/mock/new/routes.json", "{}")
        self.assertIn("TESTS 5 on the PR head, 5 on the base", self.passes())
        self.assertEqual(self.record()["gates"], [])
        self.push("Greeting.swift", "// a view\n")
        self.push("GreetingView.swift", "// a view\n")
        self.fails("UI screenshot: UI files changed but the PR body has no screenshot")
        body = json.loads(self.r.gh_state.read_text())["body"]
        self.gh(body=body + "\n![greeting](https://x/a.png)\n")
        self.passes()
        self.assertEqual(self.gate("UI screenshot")["result"], "PASS")

        # The design review is the run's own record: listed, never passed in silence.
        self.approve(CONTRACT + "\n## Design\nfigma.com/x\n")
        self.fails("design review: contract has ## Design")
        report = self.r.run_dir / "reports" / "design.json"
        report.write_text(json.dumps({"head": self.head(), "verdict": "MATCH"}))
        self.assertIn("RUN-ATTESTED design review: only the run has the record", self.passes())
        self.assertEqual(self.record()["run_attested"], ["design review"])
        report.write_text("[]")
        self.fails("design review: ")
        report.write_text(json.dumps({"head": "0" * 40, "verdict": "MATCH"}))
        self.fails("design review does not cover HEAD")

    def test_two_packs_need_a_name(self):
        self.pack("high", "Ran 6 tests")
        self.base_commit("two packs")
        self.r.sh("git", "-C", str(self.r.root), "merge", "-q", "main", "-m", "merge")
        self.r.sh("git", "-C", str(self.r.root), "push", "-q", "origin", "HEAD")
        self.fails("the base has 2 scenario packs: name one in `[ios] check_mock`")
        config = self.r.main / ".harness" / "config.toml"
        config.write_text(config.read_text() + '\n[ios]\ncheck_mock = "high"\n')
        self.base_commit("name it")
        self.assertIn("TESTS 6 on the PR head, 6 on the base", self.passes())


class Gates(unittest.TestCase):
    def test_every_adapter_gate_says_what_the_verifier_does_with_it(self):
        for ad in core.all_adapters():
            for gate in ad.gates:
                self.assertEqual(sum(map(bool, (gate.again, gate.attest, gate.stays))), 1, gate.name)
        self.assertEqual([(g.name, "again" if g.again else "attest" if g.attest else "stays") for g in ios.GATES],
                         [("claimed simulator", "stays"), ("design review", "attest"), ("UI screenshot", "again"),
                          ("tx disarmed", "stays")])

    def test_a_released_document_a_run_could_write_is_not_used(self):
        with patch.object(api, "load_openapi_source", side_effect=AssertionError("read")):
            for source in ("http://localhost:9/x", "http://127.0.0.1/x", "/tmp/x.json", ""):
                c = type("C", (), {"config": {"api": {"contract_base": source}}, "main": Path(os.curdir),
                                   "state": lambda self: {"base_sha": "HEAD"}})()
                self.assertIsNone(api.released_spec(c), source)


if __name__ == "__main__":
    unittest.main()

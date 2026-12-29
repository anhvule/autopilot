import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from support import GUARD, HARNESS, LAUNCH, REPO_REALITY, Repo

sys.path.insert(0, str(HARNESS.parent))
from adapters import ios  # noqa: E402

FAKE_SIMCTL = Path(__file__).resolve().parent / "fake_simctl.py"
FAKE_AXE = Path(__file__).resolve().parent / "fake_axe.py"
IOS_CONFIG = """
[adapter]
name = "ios"

[app]
moves_value = true

[ios]
mock_launch_args = "-HarnessBaseURL http://127.0.0.1:{mock_port}"
"""
CONTRACT = """# ABC-1 — Buy screen
## Goal
Users see the buy screen.
## Acceptance
1. Buy screen shows the fee
2. Buying moves funds on a test account
## Design
Figma node 12:34
## Open
none

""" + REPO_REALITY
INTENT = ("Risk areas: transactions\n## Acceptance\n"
          "- A1 [sim] Buy screen shows the fee\n- A2 [tx, risk:transactions] Buying moves funds\n")
SNAPSHOT = {"content": [{"type": "text", "text": json.dumps({"elements": [
    {"ref": "e1", "role": "button", "label": "Settings",
     "frame": {"x": 0, "y": 0, "width": 80, "height": 40}},
    {"ref": "e2", "role": "button", "label": "Buy now", "identifier": "buyButton",
     "frame": {"x": 0, "y": 80, "width": 80, "height": 40}},
    {"ref": "e3", "role": "button", "label": "Next", "identifier": "confirmPaymentButton",
     "frame": {"x": 0, "y": 160, "width": 80, "height": 40}}]})}]}


def capture_screen(r, path: Path, *labels: str) -> None:
    """Record a simulator screenshot the way an iOS run does: snapshot_ui, then screenshot."""
    elements = [{"ref": f"e{i}", "role": "text", "label": label} for i, label in enumerate(labels, 1)]

    def post(tool, response):
        event = {"hook_event_name": "PostToolUse", "tool_name": tool, "tool_input": {},
                 "tool_response": response, "cwd": str(r.main)}
        p = subprocess.run([sys.executable, "-I", str(LAUNCH), str(GUARD)],
                           input=json.dumps(event), env=r.env, capture_output=True, text=True)
        if p.returncode:
            raise AssertionError(p.stderr)

    post("mcp__mobilebuildmcp__snapshot_ui",
         {"content": [{"type": "text", "text": json.dumps({"elements": elements})}]})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG fake")
    post("mcp__mobilebuildmcp__screenshot",
         {"content": [{"type": "text", "text": f"Screenshot captured\n{path}"}]})


class IOSRepo(Repo):
    def __init__(self, test_cmd="", contract=CONTRACT):
        super().__init__(contract=contract, test_cmd=test_cmd)
        self.sim_state = Path(self.tmp.name) / "simctl.json"
        self.env["HARNESS_SIMCTL"] = f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_SIMCTL))}"
        self.env["FAKE_SIMCTL_STATE"] = str(self.sim_state)
        self.env["HARNESS_CLAUDE"] = "true"
        cfg = self.main / ".harness" / "config.toml"
        cfg.write_text(cfg.read_text().replace('[repo]', IOS_CONFIG + '\n[repo]'))
        self.h("init", "ABC-1")
        (self.run_dir / "intent.md").write_text(INTENT)

    def sims(self):
        return json.loads(self.sim_state.read_text())["devices"]


class Detect(unittest.TestCase):
    def test_xcode_project_commands(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for rel in ("App.xcodeproj/project.pbxproj", "App.xcodeproj/xcshareddata/xcschemes/App.xcscheme",
                        "App.xcodeproj/xcshareddata/xcschemes/AppTests.xcscheme",
                        "App.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved",
                        "AppTests.xctestplan", ".swiftlint.yml"):
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text("")
            found = ios.detect(root)
        self.assertEqual(found["scheme"], "App")
        self.assertIn("build-for-testing -project App.xcodeproj -scheme App", found["typecheck"])
        self.assertIn("id={sim}", found["test"])
        self.assertIn("-testPlan AppTests", found["test"])
        self.assertEqual(found["lint"], "swiftlint lint --quiet")
        self.assertIn("-resolvePackageDependencies", found["setup"])
        self.assertEqual(ios.count_tests(found["tests_ran_regex"], "Executed 12 tests, with 0 failures"), 12)

    def test_non_xcode_repo_falls_back_to_generic(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "go.mod").write_text("module x\n")
            self.assertEqual(ios.detect(Path(d))["stack"], "go")


class Simulator(unittest.TestCase):
    def setUp(self):
        self.r = IOSRepo(test_cmd="echo 'build for {sim}' && echo 'Ran 3 tests'")
        self.addCleanup(self.r.close)

    def test_claim_boots_the_pinned_device_and_feeds_commands(self):
        r = self.r
        write_pin(r, "t.iPhone-17-Pro", NEWER_RUNTIME)
        code, out = r.h("checks", "ABC-1")
        self.assertEqual(code, 2)
        self.assertIn("ios sim claim <T>", out)
        code, out = r.h("ios", "sim", "claim", "ABC-1")
        self.assertEqual(code, 0, out)
        (udid, dev), = r.sims().items()
        self.assertEqual((dev["name"], dev["type"], dev["state"]), ("harness-ABC-1", "t.iPhone-17-Pro", "Booted"))
        self.assertIn("already claimed", r.h("ios", "sim", "claim", "ABC-1")[1])
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertIn(f"build for {udid}", (r.run_dir / "logs" / "check-test.log").read_text())
        r.h("ios", "sim", "release", "ABC-1")
        self.assertEqual(r.sims(), {})

    def test_preferred_device_falls_back_when_missing(self):
        self.assertEqual(ios.pick_device.__doc__ is not None, True)
        cfg = {"ios": {"device_type": "iPhone 99"}}
        import os
        os.environ.update({k: self.r.env[k] for k in ("HARNESS_SIMCTL", "FAKE_SIMCTL_STATE")})
        self.assertEqual(ios.pick_device(cfg)[2], "iPhone 17 Pro")
        self.assertEqual(ios.pick_device({"ios": {"device_type": "iPhone 17e"}})[2], "iPhone 17e")


class InitNotice(unittest.TestCase):
    NOTICE = "simulator proof stops at launch-level evidence"

    def init(self, claude: str) -> str:
        r = IOSRepo()
        self.addCleanup(r.close)
        r.env["HARNESS_CLAUDE"] = claude
        code, out = r.h("init", "--adhoc", "notice")
        self.assertEqual(code, 0, out)
        return out

    def test_no_ui_driver_prints_one_line(self):
        for claude in ("false", "no-such-claude-cli"):
            lines = [line for line in self.init(claude).splitlines() if self.NOTICE in line]
            self.assertEqual(len(lines), 1, claude)
            self.assertIn("XCUITest companion", lines[0])

    def test_a_ui_driver_prints_nothing(self):
        self.assertNotIn(self.NOTICE, self.init("true"))


class Mock(unittest.TestCase):
    def test_scenario_pack_serves_logs_and_stops(self):
        r = IOSRepo()
        self.addCleanup(r.close)
        pack = r.main / ".harness" / "mock" / "low-amount"
        pack.mkdir(parents=True)
        (pack / "quote.json").write_text('{"fee": "0.50"}')
        (pack / "routes.json").write_text(json.dumps({
            "GET /v1/quote": {"body_file": "quote.json"},
            "POST /v1/orders/*": {"status": 422, "body": {"code": "AMOUNT_TOO_LOW"}}}))
        code, out = r.h("ios", "mock", "start", "ABC-1", "low-amount")
        self.addCleanup(lambda: r.h("ios", "mock", "stop", "ABC-1"))
        self.assertEqual(code, 0, out)
        port = r.h("state", "ABC-1", "--get", "mock_port")[1].strip()
        base = f"http://127.0.0.1:{port}"
        self.assertEqual(json.loads(urllib.request.urlopen(f"{base}/v1/quote?x=1").read()), {"fee": "0.50"})
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(f"{base}/v1/orders/9", data=b"{}", method="POST"))
        self.assertEqual(e.exception.code, 422)
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(f"{base}/v2/unknown")
        self.assertEqual(e.exception.code, 501)
        log = [json.loads(l) for l in (r.run_dir / "verify" / "mock-requests.jsonl").read_text().splitlines()]
        self.assertEqual([l["status"] for l in log], [200, 422, 501])
        self.assertIsNone(log[2]["matched"])
        self.assertEqual(r.h("ios", "mock", "args", "ABC-1")[1].strip(), f"-HarnessBaseURL http://127.0.0.1:{port}")
        self.assertIn("STOPPED", r.h("ios", "mock", "stop", "ABC-1")[1])
        self.assertIn("MOCK down", r.h("ios", "mock", "status", "ABC-1")[1])


class Gates(unittest.TestCase):
    def setUp(self):
        self.r = IOSRepo()
        self.addCleanup(self.r.close)

    def test_tx_arming_only_for_tx_items_and_blocks_done_while_armed(self):
        r = self.r
        self.assertEqual(r.h("ios", "tx", "arm", "ABC-1", "A1", "--account", "test")[0], 1)
        self.assertEqual(r.h("ios", "tx", "arm", "ABC-1", "A2", "--account", "test-wallet-3")[0], 0)
        self.assertIn("tx is still armed", r.h("done", "ABC-1")[1])
        r.h("ios", "tx", "disarm", "ABC-1")
        self.assertNotIn("tx is still armed", r.h("done", "ABC-1")[1])

    def test_design_section_requires_match_at_head(self):
        r = self.r
        self.assertIn("record a design review", r.h("done", "ABC-1")[1])
        head = r.sh("git", "-C", str(r.root), "rev-parse", "HEAD")
        review = r.run_dir / "reports" / "d.json"
        review.write_text(json.dumps({"verdict": "MISMATCH", "head": head, "diffs": [{"what": "fee color"}]}))
        self.assertEqual(r.h("ios", "design", "ABC-1", "--file", str(review))[0], 1)
        self.assertIn("design review says MISMATCH", r.h("done", "ABC-1")[1])
        review.write_text(json.dumps({"verdict": "MATCH", "head": head, "diffs": []}))
        self.assertEqual(r.h("ios", "design", "ABC-1", "--file", str(review))[0], 0)
        self.assertNotIn("design review", r.h("done", "ABC-1")[1])

    def test_a_design_review_goes_through_the_guard_from_the_reviewer_to_done(self):
        """The path is the one `ios.md` gives the reviewer, and each step is asked of the real hook first (ticket 25)."""
        r = self.r
        steps = (HARNESS.parents[1] / "references" / "ios.md").read_text().split("## Design review", 1)[1]
        out = r.main / re.search(r"OUT=(\S+?)`", steps)[1].replace("<T>", "ABC-1")
        recorded = r.run_dir / "reports" / "design.json"
        self.assertNotEqual(out, recorded)
        record = f"python3 {HARNESS} ios design ABC-1 --file {out}"

        def review(verdict, diffs, code):
            text = json.dumps({"verdict": verdict, "head": r.sh("git", "-C", str(r.root), "rev-parse", "HEAD"), "diffs": diffs})
            self.assertEqual(r.guard("Write", {"file_path": str(out), "content": text}), (0, ""))
            out.write_text(text)
            self.assertEqual(r.guard("Bash", {"command": record}), (0, ""))
            self.assertEqual(r.h("ios", "design", "ABC-1", "--file", str(out))[0], code)
            self.assertEqual(json.loads(recorded.read_text()), json.loads(text))

        review("MISMATCH", [{"what": "fee color"}], 1)
        self.assertIn("design review says MISMATCH", r.h("done", "ABC-1")[1])
        # The verdict changes by a new review only, not by hand.
        for tool, inp in (("Write", {"file_path": str(recorded)}), ("Edit", {"file_path": str(recorded)}),
                          ("Bash", {"command": f"sed -i s/MISMATCH/MATCH/ {recorded}"}),
                          ("Bash", {"command": f"cp {out} {recorded}"})):
            code, err = r.guard(tool, inp)
            self.assertEqual(code, 2, inp)
            self.assertIn("harness ios design ABC-1 --file task/ABC-1/reports/design-review.json", err)
        self.assertEqual(r.guard("Read", {"file_path": str(recorded)}), (0, ""))
        r.write("App/Fee.swift", "struct Fee {}\n")
        r.commit("App/Fee.swift")
        self.assertIn("design review does not cover HEAD", r.h("done", "ABC-1")[1])
        review("MATCH", [], 0)
        self.assertNotIn("design review", r.h("done", "ABC-1")[1])

    def test_ui_diff_needs_a_screenshot_and_media_goes_to_its_own_branch(self):
        r = self.r
        r.write("App/BuyView.swift", "struct BuyView {}\n")
        r.commit("App/BuyView.swift")
        self.assertIn("no screenshot", r.h("done", "ABC-1")[1])
        shot = r.run_dir / "verify" / "A1.png"
        capture_screen(r, shot, "Buy screen")
        code, out = r.h("ios", "media", "ABC-1", str(shot))
        self.assertEqual(code, 0, out)
        self.assertIn("![A1](", out)
        heads = r.sh("git", "ls-remote", str(r.origin))
        self.assertIn("refs/heads/harness-media/abc-1", heads)
        branch = r.sh("git", "-C", str(r.root), "branch", "--show-current")
        self.assertEqual(r.sh("git", "-C", str(r.root), "ls-tree", "-r", "--name-only", branch).count("A1.png"), 0)
        # a second upload builds on the first commit (fast-forward, no force)
        shot2 = r.run_dir / "verify" / "A2.png"
        capture_screen(r, shot2, "Fee line")
        self.assertEqual(r.h("ios", "media", "ABC-1", str(shot2))[0], 0)
        tree = r.sh("git", "ls-tree", "-r", "--name-only", "refs/heads/harness-media/abc-1")
        self.assertEqual(sorted(tree.split()), ["ABC-1/A1.png", "ABC-1/A2.png"])

    def test_cleanup_releases_simulator(self):
        r = self.r
        write_pin(r, "t.iPhone-17-Pro", NEWER_RUNTIME)
        r.h("ios", "sim", "claim", "ABC-1")
        r.force_state(pr="https://github.com/acme/repo/pull/1")
        r.gh_state.write_text(json.dumps({"state": "MERGED", "url": "u", "isDraft": True, "body": ""}))
        code, out = r.h("cleanup", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("RELEASED simulator", out)
        self.assertEqual(r.sims(), {})


class SecretScreens(unittest.TestCase):
    def setUp(self):
        self.r = IOSRepo()
        self.addCleanup(self.r.close)

    def post(self, tool, response):
        event = {"hook_event_name": "PostToolUse", "tool_name": tool, "tool_input": {},
                 "tool_response": response, "cwd": str(self.r.main)}
        p = subprocess.run([sys.executable, "-I", str(LAUNCH), str(GUARD)],
                           input=json.dumps(event), env=self.r.env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)

    def snapshot(self, *labels):
        elements = [{"ref": f"e{i}", "role": "text", "label": label} for i, label in enumerate(labels, 1)]
        self.post("mcp__mobilebuildmcp__snapshot_ui",
                  {"content": [{"type": "text", "text": json.dumps({"elements": elements})}]})

    def shoot(self, name, *, structured=False):
        path = self.r.run_dir / "verify" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\x89PNG fake")
        if structured:
            response = {"artifacts": {"screenshotPath": str(path)}}
        else:
            response = {"content": [{"type": "text", "text": f"Screenshot captured\n{path}"}]}
        self.post("mcp__mobilebuildmcp__screenshot", response)
        return path

    def test_recovery_phrase_is_logged_and_refused(self):
        r = self.r
        self.snapshot("Recovery phrase", "Copy")
        shot = self.shoot("phrase.png", structured=True)
        log = json.loads((r.run_dir / "verify" / "captures.json").read_text())
        self.assertEqual(log, [{"path": str(shot.resolve()), "labels": ["Recovery phrase", "Copy"]}])
        code, out = r.h("ios", "media", "ABC-1", str(shot))
        self.assertEqual(code, 1, out)
        self.assertIn("secret screen", out)
        self.assertIn("recovery phrase", out)
        self.assertNotIn("harness-media", r.sh("git", "ls-remote", str(r.origin)))

    def test_each_builtin_secret_word_is_refused(self):
        for word in ("seed", "private key", "mnemonic", "OTP"):
            with self.subTest(word=word):
                self.snapshot(word)
                shot = self.shoot(f"{word.split()[0]}.png")
                code, out = self.r.h("ios", "media", "ABC-1", str(shot))
                self.assertEqual(code, 1, out)
                self.assertIn("secret screen", out)
                self.assertIn(word.lower(), out.lower())

    def test_image_never_captured_is_refused(self):
        shot = self.r.run_dir / "verify" / "loose.png"
        shot.parent.mkdir(parents=True, exist_ok=True)
        shot.write_bytes(b"\x89PNG fake")
        code, out = self.r.h("ios", "media", "ABC-1", str(shot))
        self.assertEqual(code, 1, out)
        self.assertIn("capture log", out)
        self.assertNotIn("harness-media", self.r.sh("git", "ls-remote", str(self.r.origin)))

    def test_screenshot_without_a_snapshot_is_not_a_capture(self):
        shot = self.shoot("nosnap.png")
        self.assertFalse((self.r.run_dir / "verify" / "captures.json").exists())
        code, out = self.r.h("ios", "media", "ABC-1", str(shot))
        self.assertEqual(code, 1, out)
        self.assertIn("capture log", out)

    def test_ordinary_capture_is_pushed(self):
        r = self.r
        self.snapshot("Recovery phrase")
        self.snapshot("Settings", "Buy now")
        shot = self.shoot("A1.png")
        log = json.loads((r.run_dir / "verify" / "captures.json").read_text())
        self.assertEqual(log[-1]["labels"], ["Settings", "Buy now"])
        code, out = r.h("ios", "media", "ABC-1", str(shot))
        self.assertEqual(code, 0, out)
        self.assertIn("![A1](", out)
        self.assertNotIn("FLAG", out)
        self.assertNotIn("secret screen", out)
        heads = r.sh("git", "ls-remote", str(r.origin))
        self.assertIn("refs/heads/harness-media/abc-1", heads)
        branch = r.sh("git", "-C", str(r.root), "branch", "--show-current")
        self.assertEqual(r.sh("git", "-C", str(r.root), "ls-tree", "-r", "--name-only", branch).count("A1.png"), 0)

    def test_configured_secret_word_is_refused(self):
        cfg = self.r.main / ".harness" / "config.toml"
        cfg.write_text(cfg.read_text().replace("[ios]\n", '[ios]\nsecret_words = ["vault code"]\n'))
        self.snapshot("Vault code")
        shot = self.shoot("vault.png")
        code, out = self.r.h("ios", "media", "ABC-1", str(shot))
        self.assertEqual(code, 1, out)
        self.assertIn("secret screen", out)
        self.assertIn("vault code", out)

    def test_empty_snapshot_keeps_the_secret_screen(self):
        self.snapshot("Recovery phrase")
        self.post("mcp__mobilebuildmcp__snapshot_ui",
                  {"content": [{"type": "text", "text": "no elements"}]})
        shot = self.shoot("still.png", structured=True)
        code, out = self.r.h("ios", "media", "ABC-1", str(shot))
        self.assertEqual(code, 1, out)
        self.assertIn("secret screen", out)
        self.assertIn("recovery phrase", out)

    def test_another_tool_does_not_clear_secret_labels(self):
        self.snapshot("Recovery phrase")
        self.post("mcp__mobilebuildmcp__tap",
                  {"content": [{"type": "text", "text": json.dumps({"ref": "e1", "label": "Close"})}]})
        shot = self.shoot("aftertap.png", structured=True)
        code, out = self.r.h("ios", "media", "ABC-1", str(shot))
        self.assertEqual(code, 1, out)
        self.assertIn("recovery phrase", out)

    def test_framed_secret_snapshot_is_refused(self):
        elements = [{"ref": "e1", "role": "text", "label": "Recovery phrase",
                     "frame": {"x": 0, "y": 0, "width": 10, "height": 10}}]
        self.post("mcp__mobilebuildmcp__snapshot_ui",
                  {"content": [{"type": "text", "text": json.dumps({"elements": elements})}]})
        shot = self.shoot("framed.png", structured=True)
        code, out = self.r.h("ios", "media", "ABC-1", str(shot))
        self.assertEqual(code, 1, out)
        self.assertIn("recovery phrase", out)

    def test_private_keychain_is_not_a_secret_screen(self):
        self.snapshot("Private keychain")
        shot = self.shoot("keychain.png")
        code, out = self.r.h("ios", "media", "ABC-1", str(shot))
        self.assertEqual(code, 0, out)
        self.assertNotIn("secret screen", out)

    def test_a_recorded_video_is_pushed(self):
        self.snapshot("Buy screen")
        path = self.r.run_dir / "verify" / "walk.mp4"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\x00mp4")
        self.post("mcp__mobilebuildmcp__screenshot",
                  {"content": [{"type": "text", "text": f"Recording\n{path}"}]})
        code, out = self.r.h("ios", "media", "ABC-1", str(path))
        self.assertEqual(code, 0, out)
        self.assertIn("![walk](", out)

    def test_dev_menu_is_accepted_with_a_flag(self):
        r = self.r
        self.snapshot("Dev menu", "Feature flags")
        shot = self.shoot("debug.png")
        code, out = r.h("ios", "media", "ABC-1", str(shot))
        self.assertEqual(code, 0, out)
        self.assertIn("FLAG dev-menu", out)
        self.assertIn("dev menu", out)
        self.assertIn("![debug](", out)
        self.assertIn("refs/heads/harness-media/abc-1", r.sh("git", "ls-remote", str(r.origin)))

    def test_one_secret_file_blocks_the_whole_push(self):
        self.snapshot("Settings")
        ok = self.shoot("ok.png")
        self.snapshot("Recovery phrase")
        secret = self.shoot("secret.png", structured=True)
        code, out = self.r.h("ios", "media", "ABC-1", str(ok), str(secret))
        self.assertEqual(code, 1, out)
        self.assertIn("secret.png", out)
        self.assertIn("recovery phrase", out)
        self.assertNotIn("harness-media", self.r.sh("git", "ls-remote", str(self.r.origin)))


class TapGuard(unittest.TestCase):
    def setUp(self):
        self.r = IOSRepo()
        self.addCleanup(self.r.close)
        self.tap = "mcp__mobilebuildmcp__tap"

    def post(self, response, tool="mcp__mobilebuildmcp__snapshot_ui"):
        import subprocess
        from support import GUARD
        event = {"hook_event_name": "PostToolUse", "tool_name": tool,
                 "tool_input": {}, "tool_response": response, "cwd": str(self.r.main)}
        subprocess.run([sys.executable, "-I", str(GUARD)], input=json.dumps(event), env=self.r.env, check=True, text=True)

    def blocked(self, tool, inp):
        return self.r.guard(tool, inp)[0] == 2

    def test_value_taps_need_an_armed_tx(self):
        self.assertTrue(self.blocked(self.tap, {"elementRef": "e1"}))  # nothing snapshotted yet
        self.post(SNAPSHOT)
        self.assertFalse(self.blocked(self.tap, {"elementRef": "e1"}))
        self.assertTrue(self.blocked(self.tap, {"elementRef": "e2"}))  # label "Buy now"
        self.assertTrue(self.blocked(self.tap, {"elementRef": "e3"}))  # id confirmPaymentButton
        self.assertTrue(self.blocked(self.tap, {"elementRef": "e9"}))  # unknown ref
        self.assertTrue(self.blocked("mcp__mobilebuildmcp__touch", {"x": 10, "y": 10}))
        self.assertTrue(self.blocked("mcp__mobilebuildmcp__batch",
                                     {"steps": [{"action": "tap", "elementRef": "e1"}, {"action": "tap", "elementRef": "e2"}]}))
        self.assertFalse(self.blocked("mcp__mobilebuildmcp__snapshot_ui", {}))
        self.r.h("ios", "tx", "arm", "ABC-1", "A2", "--account", "test-wallet")
        self.assertFalse(self.blocked(self.tap, {"elementRef": "e2"}))

    def test_text_snapshots_parse_too(self):
        self.post({"content": [{"type": "text", "text":
                                'e1 button "Home" [0,0,40,40]\n'
                                'e2 button "Send money" id=sendButton [100,0,40,40]'}]})
        self.assertFalse(self.blocked(self.tap, {"elementRef": "e1"}))
        self.assertTrue(self.blocked(self.tap, {"elementRef": "e2"}))

    def test_apps_that_move_no_value_are_not_guarded(self):
        cfg = self.r.main / ".harness" / "config.toml"
        cfg.write_text(cfg.read_text().replace("moves_value = true", "moves_value = false"))
        self.assertFalse(self.blocked(self.tap, {"elementRef": "e2"}))

    def arm(self):
        code, out = self.r.h("ios", "tx", "arm", "ABC-1", "A2", "--account", "test-wallet")
        self.assertEqual(code, 0, out)
        return out

    def test_one_arming_allows_one_value_tap_then_refuses(self):
        """One tx arming lets one value-moving tap through the hook, then the next is refused."""
        self.post(SNAPSHOT)
        self.arm()
        code, err = self.r.guard(self.tap, {"elementRef": "e2"}, cwd=self.r.root)
        self.assertEqual(code, 0, err)
        code, err = self.r.guard(self.tap, {"elementRef": "e2"}, cwd=self.r.root)
        self.assertEqual(code, 2, err)
        self.assertIn("value-moving", err)
        # A settings tap does not spend the arming, and a raw touch never does.
        self.arm()
        self.assertEqual(self.r.guard(self.tap, {"elementRef": "e1"}, cwd=self.r.root)[0], 0)
        code, err = self.r.guard("mcp__mobilebuildmcp__touch", {"x": 10, "y": 10}, cwd=self.r.root)
        self.assertEqual(code, 2, err)
        code, err = self.r.guard(self.tap, {"elementRef": "e2"}, cwd=self.r.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.r.guard(self.tap, {"elementRef": "e3"}, cwd=self.r.root)[0], 2)
        # One arming covers one value-moving control, including inside a batch with a safe tap.
        self.arm()
        code, err = self.r.guard(
            "mcp__mobilebuildmcp__batch",
            {"steps": [{"action": "tap", "elementRef": "e2"}, {"action": "tap", "elementRef": "e3"}]},
            cwd=self.r.root)
        self.assertEqual(code, 2, err)
        self.assertNotEqual(self.r.h("state", "ABC-1", "--get", "tx_armed")[1].strip(), "")
        code, err = self.r.guard(
            "mcp__mobilebuildmcp__batch",
            {"steps": [{"action": "tap", "elementRef": "e1"}, {"action": "tap", "elementRef": "e2"}]},
            cwd=self.r.root)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.r.guard(self.tap, {"elementRef": "e2"}, cwd=self.r.root)[0], 2)

    def test_arming_past_15_minutes_refuses_the_tap(self):
        self.post(SNAPSHOT)
        self.arm()
        expired = time.time() - 15 * 60 - 1
        self.r.force_state(tx_armed_at=str(expired))
        code, err = self.r.guard(self.tap, {"elementRef": "e2"})
        self.assertEqual(code, 2, err)
        self.assertIn("value-moving", err)
        self.assertEqual(self.r.h("state", "ABC-1", "--get", "tx_armed")[1].strip(), "A2")

    def test_arming_and_consumed_tap_are_journal_lines(self):
        self.post(SNAPSHOT)
        self.arm()
        journal = (self.r.run_dir / "journal.md").read_text()
        self.assertIn("tx armed", journal)
        self.assertIn("one tap", journal)
        code, err = self.r.guard(self.tap, {"elementRef": "e2"})
        self.assertEqual(code, 0, err)
        journal = (self.r.run_dir / "journal.md").read_text()
        self.assertIn("tx tap consumed", journal)
        self.assertIn("Buy now", journal)
        self.assertEqual(self.r.h("state", "ABC-1", "--get", "tx_armed")[1].strip(), "")

    def framed(self, *elements):
        """Post a mobilebuildmcp 2.7.1 snapshot: compact text plus structured frames.

        elements are (ref, label, identifier, frame or None). frame is (x, y, width, height).
        The compact text is what the model reads; the frames live in structuredContent.
        """
        lines = ["Targets — ref|action|role|label|value|id"]
        structured = []
        for ref, label, ident, frame in elements:
            lines.append(f"{ref}|tap|button|{label}||{ident}")
            el = {"ref": ref, "role": "button", "label": label, "actions": ["tap"]}
            if ident:
                el["identifier"] = ident
            if frame is not None:
                el["frame"] = {"x": frame[0], "y": frame[1], "width": frame[2], "height": frame[3]}
            structured.append(el)
        self.post({
            "content": [{"type": "text", "text": "\n".join(lines)}],
            "structuredContent": {
                "schema": "mobilebuildmcp.output.capture-result",
                "schemaVersion": "2",
                "result": {"kind": "capture-result", "didError": False,
                           "capture": {"type": "runtime-snapshot", "elements": structured}},
            },
        })

    def age_snapshot(self, seconds):
        path = self.r.run_dir / "verify" / "ui-refs.json"
        data = json.loads(path.read_text())
        data["at"] = time.time() - seconds
        path.write_text(json.dumps(data))

    def test_a_tap_covered_by_a_later_send_is_refused(self):
        """The centre of Settings lands on a Send button drawn later, so the tap is refused."""
        # Settings centre is (50, 20). Send occupies x 40–80, y 0–40.
        self.framed(("e1", "Settings", "", (0, 0, 100, 40)),
                    ("e2", "Send", "sendButton", (40, 0, 40, 40)))
        self.arm()
        code, err = self.r.guard(self.tap, {"elementRef": "e1"})
        self.assertEqual(code, 2, err)
        self.assertIn("Send", err)
        self.assertIn("covered", err)
        self.assertEqual(self.r.h("state", "ABC-1", "--get", "tx_armed")[1].strip(), "A2")

    def test_the_same_tap_is_allowed_when_nothing_covers_its_centre(self):
        """Send elsewhere, or drawn underneath, does not block a Settings tap."""
        self.framed(("e1", "Settings", "", (0, 0, 100, 40)),
                    ("e2", "Send", "sendButton", (200, 0, 40, 40)))
        self.assertEqual(self.r.guard(self.tap, {"elementRef": "e1"})[0], 0)
        # A later Send that only covers a corner, not the centre, stays allowed.
        self.framed(("e1", "Settings", "", (0, 0, 100, 40)),
                    ("e2", "Send", "sendButton", (0, 0, 40, 40)))
        self.assertEqual(self.r.guard(self.tap, {"elementRef": "e1"})[0], 0)
        # An earlier Send drawn under Settings is not a cover.
        self.framed(("e1", "Send", "sendButton", (0, 0, 100, 40)),
                    ("e2", "Settings", "", (0, 0, 100, 40)))
        self.assertEqual(self.r.guard(self.tap, {"elementRef": "e2"})[0], 0)
        # A later control that is not value-moving can cover the centre.
        self.framed(("e1", "Settings", "", (0, 0, 100, 40)),
                    ("e2", "Cancel", "", (40, 0, 40, 40)))
        self.assertEqual(self.r.guard(self.tap, {"elementRef": "e1"})[0], 0)
        # The point lands on the topmost control. Cancel drawn over Send is not a value tap.
        self.framed(("e1", "Settings", "", (0, 0, 100, 40)),
                    ("e2", "Send", "sendButton", (40, 0, 40, 40)),
                    ("e3", "Cancel", "", (40, 0, 40, 40)))
        self.assertEqual(self.r.guard(self.tap, {"elementRef": "e1"})[0], 0)

    def test_confirm_tap_needs_one_arming_and_consumes_it(self):
        self.framed(("e1", "Confirm", "", (0, 0, 80, 40)))
        code, err = self.r.guard(self.tap, {"elementRef": "e1"})
        self.assertEqual(code, 2, err)
        self.assertIn("value-moving", err)
        self.arm()
        code, err = self.r.guard(self.tap, {"elementRef": "e1"})
        self.assertEqual(code, 0, err)
        code, err = self.r.guard(self.tap, {"elementRef": "e1"})
        self.assertEqual(code, 2, err)
        self.assertIn("value-moving", err)
        self.assertEqual(self.r.h("state", "ABC-1", "--get", "tx_armed")[1].strip(), "")

    def test_approve_words_need_one_arming(self):
        cfg = self.r.main / ".harness" / "config.toml"
        cfg.write_text(cfg.read_text().replace("[ios]\n", '[ios]\napprove_words = ["authorize"]\n'))
        self.framed(("e1", "Authorize", "", (0, 0, 80, 40)))
        code, err = self.r.guard(self.tap, {"elementRef": "e1"})
        self.assertEqual(code, 2, err)
        self.assertIn("value-moving", err)
        self.assertIn("Authorize", err)
        self.arm()
        self.assertEqual(self.r.guard(self.tap, {"elementRef": "e1"})[0], 0)
        self.assertEqual(self.r.guard(self.tap, {"elementRef": "e1"})[0], 2)
        self.assertEqual(self.r.h("state", "ABC-1", "--get", "tx_armed")[1].strip(), "")

    def test_a_snapshot_older_than_60_seconds_refuses_the_tap(self):
        self.framed(("e1", "Settings", "", (0, 0, 80, 40)))
        self.age_snapshot(61)
        code, err = self.r.guard(self.tap, {"elementRef": "e1"})
        self.assertEqual(code, 2, err)
        self.assertIn("60", err)
        self.arm()
        code, err = self.r.guard(self.tap, {"elementRef": "e1"})
        self.assertEqual(code, 2, err)
        self.assertEqual(self.r.h("state", "ABC-1", "--get", "tx_armed")[1].strip(), "A2")

    def compact(self, rows, count=None):
        """A mobilebuildmcp 2.7.1 snapshot: pipe rows, no frames.

        rows are (ref, label, value, identifier). count defaults to the row count.
        """
        lines = [f"{ref}|tap|button|{label}|{value}|{ident}" for ref, label, value, ident in rows]
        if count is None:
            count = len(lines)
        self.post({
            "content": [{"type": "text", "text": "Targets — ref|action|role|label|value|id\n" + "\n".join(lines)}],
            "structuredContent": {
                "schema": "mobilebuildmcp.output.capture-result",
                "schemaVersion": "2",
                "data": {"capture": {"type": "runtime-snapshot", "count": count,
                                     "targets": lines, "scroll": [], "text": []}},
            },
        })

    def test_a_compact_snapshot_allows_a_screen_with_no_value_control(self):
        """The pinned driver sends no frames. A screen that lists none is safe to tap."""
        self.compact([("e1", "Settings", "", "")])
        self.assertEqual(self.r.guard(self.tap, {"elementRef": "e1"})[0], 0)

    def test_a_compact_snapshot_refuses_while_a_value_control_is_listed(self):
        """Without frames the guard cannot see what a tap would hit, so any tap is refused."""
        self.compact([("e1", "Settings", "", ""), ("e2", "Send", "", "sendButton")])
        self.arm()
        code, err = self.r.guard(self.tap, {"elementRef": "e1"})
        self.assertEqual(code, 2, err)
        self.assertIn("Send", err)
        self.assertIn("frame", err)
        code, err = self.r.guard(self.tap, {"elementRef": "e2"})
        self.assertEqual(code, 2, err)
        self.assertEqual(self.r.h("state", "ABC-1", "--get", "tx_armed")[1].strip(), "A2")
        # The accessible value sits in its own column: `e1|tap|button||Send|`.
        self.compact([("e1", "", "Send", "")])
        code, err = self.r.guard(self.tap, {"elementRef": "e1"})
        self.assertEqual(code, 2, err)
        self.assertIn("Send", err)

    def test_a_compact_snapshot_that_hides_elements_refuses_the_tap(self):
        self.compact([("e1", "Settings", "", "")], count=40)
        code, err = self.r.guard(self.tap, {"elementRef": "e1"})
        self.assertEqual(code, 2, err)
        self.assertIn("every element", err)

    def test_a_covered_long_press_and_a_covered_batch_step_are_refused(self):
        self.framed(("e1", "Settings", "", (0, 0, 100, 40)),
                    ("e2", "Send", "sendButton", (40, 0, 40, 40)))
        self.arm()
        code, err = self.r.guard("mcp__mobilebuildmcp__long_press", {"elementRef": "e1"})
        self.assertEqual(code, 2, err)
        self.assertIn("covered", err)
        code, err = self.r.guard(
            "mcp__mobilebuildmcp__batch",
            {"steps": [{"action": "tap", "elementRef": "e1"}, {"action": "tap", "elementRef": "e2"}]})
        self.assertEqual(code, 2, err)
        self.assertEqual(self.r.h("state", "ABC-1", "--get", "tx_armed")[1].strip(), "A2")

    def test_a_tap_result_does_not_replace_the_snapshot(self):
        self.framed(("e1", "Settings", "", (0, 0, 100, 40)),
                    ("e2", "Send", "sendButton", (40, 0, 40, 40)))
        self.post({"elements": [{"ref": "e1", "label": "Settings",
                                 "frame": {"x": 0, "y": 0, "width": 100, "height": 40}}]},
                  tool="mcp__mobilebuildmcp__tap")
        code, err = self.r.guard(self.tap, {"elementRef": "e1"})
        self.assertEqual(code, 2, err)
        self.assertIn("covered", err)

    def test_the_snapshot_cache_cannot_be_rewritten(self):
        path = self.r.run_dir / "verify" / "ui-refs.json"
        code, err = self.r.guard("Write", {"file_path": str(path)})
        self.assertEqual(code, 2, err)
        self.assertIn("ui-refs.json", err)
        code, err = self.r.guard("Bash", {"command": f"echo reset > {path}"})
        self.assertEqual(code, 2, err)
        self.assertIn("ui-refs.json", err)

    def test_approve_is_refused_until_armed(self):
        self.framed(("e1", "Approve", "", (0, 0, 80, 40)))
        code, err = self.r.guard(self.tap, {"elementRef": "e1"})
        self.assertEqual(code, 2, err)
        self.assertIn("value-moving", err)
        self.arm()
        self.assertEqual(self.r.guard(self.tap, {"elementRef": "e1"})[0], 0)
        self.assertEqual(self.r.guard(self.tap, {"elementRef": "e1"})[0], 2)

    SHELL_TAPS = (
        "axe tap 10 20",
        "/usr/local/bin/axe button Buy",
        "sudo axe tap 10 20",
        "sudo -n axe tap",
        "sudo -- axe tap",
        "/usr/bin/sudo axe tap",
        "command cliclick c:1,2",
        "env -i axe tap",
        "env PATH=/usr/bin axe tap",
        "/usr/bin/env axe tap",
        "nice -n 10 axe tap",
        "A=1 axe tap 10 20",
        "PATH=/usr/bin axe tap 10 20",
        "cd /tmp\naxe tap 10 20",
        '"axe" tap',
        "'/usr/local/bin/axe' tap",
        "idb ui tap --udid SIM 10 20",
        "idb --udid SIM ui tap 10 20",
        "idb --log DEBUG ui tap 1 2",
        "cliclick c:100,200",
        "osascript -e 'tell application \"System Events\" to click at {20, 20}'",
        "osascript -e 'perform action \"AXPress\"'",
        "osascript -e 'do shell script \"axe tap 10 20\"'",
    )

    def test_shell_tap_tools_refused_during_ios_run_armed_or_not(self):
        for cmd in self.SHELL_TAPS:
            code, err = self.r.guard("Bash", {"command": cmd}, cwd=self.r.root)
            self.assertEqual(code, 2, cmd + "\n" + err)
            self.assertIn("UI driver", err)
        self.arm()
        for cmd in self.SHELL_TAPS:
            code, err = self.r.guard("Bash", {"command": cmd}, cwd=self.r.root)
            self.assertEqual(code, 2, cmd + "\n" + err)
            self.assertIn("UI driver", err)
        # Not a tap: idb without ui, a notification, and the word axe as text stay allowed.
        for cmd in ("idb list-targets", "osascript -e 'display notification \"done\"'",
                    "osascript -e 'display notification \"click me\"'", "echo axe is a tool"):
            code, err = self.r.guard("Bash", {"command": cmd}, cwd=self.r.root)
            self.assertEqual(code, 0, cmd + "\n" + err)

    def test_shell_tap_tools_allowed_outside_an_ios_run(self):
        other = Repo()
        self.addCleanup(other.close)
        other.h("init", "ABC-1")
        for cmd in self.SHELL_TAPS:
            code, err = other.guard("Bash", {"command": cmd})
            self.assertEqual(code, 0, cmd + "\n" + err)
        code, err = self.r.guard("Bash", {"command": "axe tap 10 20"}, cwd="/tmp")
        self.assertEqual(code, 0, err)

    # Forms that hide a command: eval, a variable command word, bash -c / sh -c.
    # Plain `bash -c` and `sh -c` are already refused in every harness repo; the
    # paths, flag clusters and backslash spellings below are the ones that slip past.
    INDIRECT = (
        'eval "echo hi"',
        "eval echo hi",
        '/usr/bin/eval "echo hi"',
        'sudo eval "echo hi"',
        'command eval "echo hi"',
        'A=1 eval "echo hi"',
        'builtin eval "echo hi"',
        'builtin command eval "echo hi"',
        'nice -n 10 eval "echo hi"',
        'echo ready; eval "echo hi"',
        'echo ready\neval "echo hi"',
        '\\eval "echo hi"',
        "$cmd",
        "${cmd}",
        '"$cmd"',
        '"${cmd}"',
        "sudo $cmd",
        "env $cmd",
        'A=1 "$cmd"',
        "echo ready && ${cmd}",
        '/bin/bash -c "echo hi"',
        '/bin/sh -c "echo hi"',
        'bash -lc "echo hi"',
        'sh -lc "echo hi"',
        'bash --posix -c "echo hi"',
        '\\bash -c "echo hi"',
        'bash -c "echo hi"',
        'sh -c "echo hi"',
        'sudo bash -c "echo hi"',
    )

    # The stall rule does not see these. A prefix, a continuation, or a substitution
    # still runs them, so the iOS rule has to.
    INDIRECT_MORE = (
        '! eval "echo hi"',
        "! $cmd",
        '! /bin/bash -c "echo hi"',
        '! bash -lc "echo hi"',
        '>/tmp/x eval "echo hi"',
        '2>/dev/null eval "echo hi"',
        '>/tmp/out /bin/bash -lc "echo hi"',
        'time eval "echo hi"',
        "time $cmd",
        'time /bin/bash -c "echo hi"',
        "coproc eval echo hi",
        "{ eval echo hi; }",
        "(eval echo hi)",
        "( $cmd )",
        "for i in 1; do eval echo hi; done",
        "if true; then eval echo hi; fi",
        "while eval echo hi; do true; done",
        "f(){ eval echo hi; }; f",
        "ev\\\nal \"echo hi\"",
        "$\\\ncmd",
        "bash \\\n-lc \"echo hi\"",
        "/bin/bash \\\n-c \"echo hi\"",
        "echo $(eval echo hi)",
        "echo $($cmd)",
        "echo $(/bin/bash -lc 'echo hi')",
        "cat <(eval echo hi)",
        "$'eval' \"echo hi\"",
        "$'\\145\\166\\141\\154' \"echo hi\"",
        '$"eval" "echo hi"',
        "/usr/bin/dash -c \"echo hi\"",
        "dash -lc \"echo hi\"",
        "/bin/zsh -c \"echo hi\"",
        "zsh -lc \"echo hi\"",
        "echo 'echo hi' | bash",
        "bash <<< 'echo hi'",
        "env -S 'eval echo hi'",
        "env --split-string '$cmd'",
        "env -S '/bin/bash -lc echo hi'",
        'timeout 5 /bin/bash -c "echo hi"',
        'stdbuf -oL /bin/bash -c "echo hi"',
        "find . -exec /bin/bash -c 'echo hi' \\;",
        'xargs -I{} /bin/bash -c "{}"',
    )

    # Plain `bash -c` behind a prefix. The stall rule already refuses these everywhere.
    INDIRECT_STALL = (
        'time bash -c "echo hi"',
        'if true; then bash -c "echo hi"; fi',
    )

    def test_indirect_shell_refused_during_ios_run(self):
        for cmd in self.INDIRECT:
            code, err = self.r.guard("Bash", {"command": cmd}, cwd=self.r.root)
            self.assertEqual(code, 2, cmd + "\n" + err)
            self.assertIn("indirect shell", err)

    def test_indirect_shell_hides_behind_prefixes_quoting_and_substitutions(self):
        for cmd in self.INDIRECT_MORE + self.INDIRECT_STALL:
            code, err = self.r.guard("Bash", {"command": cmd}, cwd=self.r.root)
            self.assertEqual(code, 2, cmd + "\n" + err)
            self.assertIn("indirect shell", err)
        code, err = self.r.guard("Bash", {"command": "env -S 'axe tap 10 20'"}, cwd=self.r.root)
        self.assertEqual(code, 2, err)
        self.assertIn("UI driver", err)

    def test_indirect_shell_allowed_outside_an_ios_run(self):
        other = Repo()
        self.addCleanup(other.close)
        other.h("init", "ABC-1")
        # The global stall rule still refuses a plain inline shell. Everything the
        # iOS rule adds stays allowed when this is not an iOS run.
        for cmd in ('bash -c "echo hi"', 'sh -c "echo hi"', 'sudo bash -c "echo hi"') + self.INDIRECT_STALL:
            code, err = other.guard("Bash", {"command": cmd})
            self.assertEqual(code, 2, cmd + "\n" + err)
            self.assertIn("inline `sh -c`", err)
            self.assertNotIn("indirect shell", err)
        for cmd in self.INDIRECT_MORE:
            code, err = other.guard("Bash", {"command": cmd})
            self.assertEqual(code, 0, cmd + "\n" + err)
        for cmd in self.INDIRECT:
            if cmd in ('bash -c "echo hi"', 'sh -c "echo hi"', 'sudo bash -c "echo hi"'):
                continue
            code, err = other.guard("Bash", {"command": cmd})
            self.assertEqual(code, 0, cmd + "\n" + err)
        code, err = self.r.guard("Bash", {"command": 'eval "echo hi"'}, cwd="/tmp")
        self.assertEqual(code, 0, err)

    def test_variable_arguments_stay_allowed_during_ios_run(self):
        for cmd in (
            "echo $HOME",
            "echo ${HOME}",
            'echo "$HOME"',
            'echo "${HOME}"',
            'ls "$PWD"',
            'echo hi # eval "$cmd"',
            "echo 'the word eval'",
            "'$cmd'",
            '\\$cmd',
            '"\\$cmd"',
            "bash ./build.sh",
            "sh ./build.sh",
            "sh -x ./build.sh",
            "CMD=$HOME echo hi",
            'time echo "$HOME"',
            "echo $(date)",
            "diff <(echo a) <(echo b)",
            "echo '$(eval echo hi)'",
            "echo $HOME \\\n\"$PWD\"",
            "command -v bash",
            "$'echo' hi",
            "'\\eval'",
            "! echo hi",
            "{ echo hi; }",
            'echo f() "$HOME"',
            'echo if "$HOME"',
        ):
            code, err = self.r.guard("Bash", {"command": cmd}, cwd=self.r.root)
            self.assertEqual(code, 0, cmd + "\n" + err)


class IosReference(unittest.TestCase):
    def test_eval_is_not_listed_as_a_stated_limit(self):
        text = (Path(__file__).resolve().parents[1] / "skills" / "build" / "references" / "ios.md").read_text()
        self.assertNotIn("can still hide a tap", text)
        self.assertIn("refuses indirect shell commands", text)


FINGERPRINT_CONTRACT = """# ABC-1 — Greeting
## Goal
Users see a greeting.
## Acceptance
1. greet() returns hi
## Open
none

""" + REPO_REALITY
FINGERPRINT_INTENT = "## Acceptance\n- A1 [unit] greet() returns hi\n"
PASSING_TEST = "python3 -c \"print('Ran 1 tests')\""


class BuildFingerprint(unittest.TestCase):
    """iOS scheme, destination and Xcode version are part of the build fingerprint."""

    def setUp(self):
        self.r = IOSRepo(test_cmd=PASSING_TEST, contract=FINGERPRINT_CONTRACT)
        self.addCleanup(self.r.close)
        (self.r.run_dir / "intent.md").write_text(FINGERPRINT_INTENT)
        self.r.write("greet.py", 'def greet():\n    return "hi"\n')
        self.r.commit("greet.py")
        self.r.h("state", "ABC-1", "--set", "sim_udid=SIM-A")
        self.assertEqual(self.r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(self.r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        code, out = self.r.h("verify-index", "ABC-1")
        self.assertEqual(code, 0, out)

    def test_same_tree_different_destination_stales_the_proof(self):
        r = self.r
        code, out = r.h("done", "ABC-1")
        self.assertNotIn("no proof on build", out)
        self.assertNotIn("checks ran on", out)
        r.h("state", "ABC-1", "--set", "sim_udid=SIM-B")
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("no proof on build", out)
        self.assertIn("checks ran on", out)

    def set_commands(self, **keys: str) -> None:
        cfg = self.r.main / ".harness" / "config.toml"
        text = cfg.read_text()
        for key, value in keys.items():
            line = f"{key} = {json.dumps(value)}"
            pattern = rf"(?m)^{key} = .*$"
            if re.search(pattern, text):
                text = re.sub(pattern, line, text, count=1)
            else:
                text = text.replace("[commands]\n", "[commands]\n" + line + "\n", 1)
        cfg.write_text(text)

    def test_quoted_scheme_with_a_space_is_not_truncated(self):
        r = self.r
        self.set_commands(typecheck="true -scheme 'App Tests'")
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        code, out = r.h("verify-index", "ABC-1")
        self.assertEqual(code, 0, out)
        # The old parser stopped at the first space, so 'App Tests' and 'App' hashed the same.
        self.set_commands(typecheck="true -scheme 'App'")
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("no proof on build", out)

    def test_test_command_scheme_counts_when_typecheck_scheme_stays(self):
        r = self.r
        prove = "python3 -c \"print('Ran 1 tests')\""
        self.set_commands(typecheck="true -scheme 'App Tests'", test=f"{prove} -scheme 'App Tests'")
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        code, out = r.h("verify-index", "ABC-1")
        self.assertEqual(code, 0, out)
        self.set_commands(test=f"{prove} -scheme 'Other Tests'")
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("no proof on build", out)

    def test_same_tree_different_scheme_stales_the_proof(self):
        r = self.r
        cfg = r.main / ".harness" / "config.toml"
        cfg.write_text(cfg.read_text().replace(
            "mock_launch_args", 'scheme = "App"\nmock_launch_args', 1))
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        code, out = r.h("verify-index", "ABC-1")
        self.assertEqual(code, 0, out)
        cfg.write_text(cfg.read_text().replace('scheme = "App"', 'scheme = "AppTests"', 1))
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("no proof on build", out)

    def test_same_tree_different_xcode_version_stales_the_proof(self):
        r = self.r
        r.env["HARNESS_XCODE_VERSION"] = "Xcode 16.0"
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        code, out = r.h("verify-index", "ABC-1")
        self.assertEqual(code, 0, out)
        r.env["HARNESS_XCODE_VERSION"] = "Xcode 16.1"
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("no proof on build", out)


def log_cmd(text: str) -> str:
    """A test command that prints `text` and exits 0. No Xcode."""
    return "python3 -c " + shlex.quote("import sys; sys.stdout.write(" + repr(text) + ")")


def set_tests_ran_regex(r: IOSRepo, regex: str) -> None:
    cfg = r.main / ".harness" / "config.toml"
    line = "tests_ran_regex = " + json.dumps(regex)
    cfg.write_text(re.sub(r"(?m)^tests_ran_regex = .*$", lambda _m: line, cfg.read_text(), count=1))


def install_detected_count_regex(r: IOSRepo) -> None:
    """Use the regex `detect` would write, so checks follows the adapter default."""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        proj = root / "App.xcodeproj"
        proj.mkdir()
        (proj / "project.pbxproj").write_text("")
        regex = ios.detect(root)["tests_ran_regex"]
    set_tests_ran_regex(r, regex)


XCTEST_ZERO = "\t Executed 0 tests, with 0 failures (0 unexpected) in 0.000 (0.001) seconds\n"
XCTEST_PASS = "\t Executed 12 tests, with 0 failures (0 unexpected) in 0.123 (0.456) seconds\n"
SWIFT_TESTING_PASS = "✔ Test run with 4 tests in 1 suite passed after 0.012 seconds.\n"
SWIFT_TESTING_ONE = "✔ Test run with 1 test in 1 suite passed after 0.001 seconds.\n"
SWIFT_TESTING_ZERO = "✔ Test run with 0 tests in 1 suite passed after 0.001 seconds.\n"
UNKNOWN_LOG = "** TEST SUCCEEDED **\n"
XCODE27_LOG = Path(__file__).resolve().parent / "fixtures" / "ios" / "xcode27-test-without-building.log"
# The JAC-6 suite: 10 MonthTotalTests, 13 MoneyTests, 3 XCUITests. The count is this
# inventory, not a regex over the log. The three UI tests are repeated on Clone 2.
XCODE27_CASES = (
    "MonthTotalTests.sumsExpensesDatedInTheCurrentMonth()",
    "MonthTotalTests.includesTheFirstAndLastInstantOfTheMonth()",
    "MonthTotalTests.excludesIncome()",
    "MonthTotalTests.excludesExpensesFromOtherMonths()",
    "MonthTotalTests.excludesTheSameMonthOfAnotherYear()",
    "MonthTotalTests.isZeroWithNoEntries()",
    "MonthTotalTests.isZeroWithOnlyIncomeAndOtherMonths()",
    "MonthTotalTests.sumsDecimalsExactly()",
    "MonthTotalTests.usesTheCalendarTimeZoneForTheMonthBoundary()",
    "MonthTotalTests.followsAnEntryWhenItsKindOrDateChanges()",
    "MoneyTests.parsesPlainAndDecimalAmounts()",
    "MoneyTests.acceptsDigitsInOtherScripts()",
    "MoneyTests.usesTheLocaleDecimalSeparator()",
    "MoneyTests.rejectsMoreFractionDigitsThanTheCurrencyHas()",
    "MoneyTests.rejectsZeroNegativeAndJunk()",
    "MoneyTests.rejectsAbsurdlyLargeAmounts()",
    "MoneyTests.formatsInTheLocaleCurrency()",
    "MoneyTests.editTextKeepsDigitsTheCurrencyCannotHold()",
    "MoneyTests.fallsBackToUSDWithoutARegionCurrency()",
    "MoneyTests.dropsDirectionMarksButNotOtherInvisibleCharacters()",
    "MoneyTests.hintNamesTheDecimalSeparatorAndDigitLimit()",
    "MoneyTests.hintAsksForAWholeAmountWhenTheCurrencyHasNoDecimals()",
    "MoneyTests.editTextRoundTripsThroughParse()",
    "SpendlyUITests.testTheMonthTotalFollowsAddEditAndDelete()",
    "SpendlyUITests.testLaunchPerformance()",
    "SpendlyUITestsLaunchTests.testLaunch()",
)
XCODE27_REPEATED = XCODE27_CASES[-3:]
UDID = re.compile(
    r"\b[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\b")


CLONE_FAILURE_LOG = XCODE27_LOG.with_name("xcode27-clone-only-failure.log")
UI_TEST = "SpendlyUITests.testTheMonthTotalFollowsAddEditAndDelete()"


class TestParallelClones(unittest.TestCase):
    """`checks` prints the clone count and labels a failure seen only on a clone."""

    def check(self, log: str, exit_code: int = 0) -> tuple[int, str]:
        cmd = log_cmd(log)
        if exit_code:
            cmd = cmd[:-1] + f"; sys.exit({exit_code})'"
        r = IOSRepo(test_cmd=cmd)
        self.addCleanup(r.close)
        install_detected_count_regex(r)
        return r.h("checks", "ABC-1")

    def test_passing_run_prints_the_clone_count(self):
        code, out = self.check(XCODE27_LOG.read_text())
        self.assertEqual(code, 0, out)
        self.assertIn("parallel clones: 2", out)
        self.assertNotIn("clone-only", out)

    def test_failure_on_a_clone_is_labelled_clone_only(self):
        code, out = self.check(CLONE_FAILURE_LOG.read_text(), exit_code=65)
        self.assertEqual(code, 1, out)
        self.assertIn("parallel clones: 2", out)
        self.assertIn(f"clone-only failure: {UI_TEST}", out)
        self.assertEqual(out.count("clone-only failure:"), 1, out)

    def test_failure_also_seen_off_a_clone_is_not_labelled(self):
        off_clone = f"Test case '{UI_TEST}' failed on 'harness-JAC-6' (9.0 seconds)\n"
        code, out = self.check(CLONE_FAILURE_LOG.read_text() + off_clone, exit_code=65)
        self.assertEqual(code, 1, out)
        self.assertNotIn("clone-only", out)

    def test_run_without_clones_prints_no_clone_line(self):
        code, out = self.check(XCTEST_PASS)
        self.assertEqual(code, 0, out)
        self.assertNotIn("clone", out)


class TestCount(unittest.TestCase):
    """Zero or unreadable iOS test counts fail checks. Swift Testing summaries count."""

    def check(self, log: str, regex: str | None = None) -> tuple[int, str]:
        r = IOSRepo(test_cmd=log_cmd(log))
        self.addCleanup(r.close)
        self.repo = r
        if regex is None:
            install_detected_count_regex(r)
        else:
            set_tests_ran_regex(r, regex)
        return r.h("checks", "ABC-1")

    def recorded_count(self) -> int:
        data = json.loads((self.repo.run_dir / "verify" / "checks.json").read_text())
        return next(item["tests_ran"] for item in data["results"] if item["name"] == "test")

    def test_swift_testing_pass_counts_when_xctest_summary_is_zero(self):
        # xcodebuild still prints "Executed 0 tests" for a Swift Testing-only run.
        code, out = self.check(XCTEST_ZERO + SWIFT_TESTING_PASS + UNKNOWN_LOG)
        self.assertEqual(code, 0, out)
        self.assertIn("PASS test", out)

    def test_swift_testing_singular_summary_counts(self):
        code, out = self.check(XCTEST_ZERO + SWIFT_TESTING_ONE)
        self.assertEqual(code, 0, out)
        self.assertIn("PASS test", out)

    def test_xctest_pass_counts(self):
        code, out = self.check(XCTEST_PASS + UNKNOWN_LOG)
        self.assertEqual(code, 0, out)
        self.assertIn("PASS test", out)

    def test_executed_zero_tests_fails(self):
        code, out = self.check(XCTEST_ZERO + UNKNOWN_LOG)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL test (0 tests ran)", out)

    def test_swift_testing_zero_fails_even_when_a_suite_count_is_present(self):
        # The suite count must not be read as the number of tests.
        code, out = self.check(SWIFT_TESTING_ZERO)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL test (0 tests ran)", out)

    def test_unreadable_count_fails(self):
        code, out = self.check(UNKNOWN_LOG)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL test (0 tests ran)", out)

    def test_configured_regex_ignores_the_default_patterns(self):
        # "Executed 12" would pass the default. The override does not read it.
        code, out = self.check(XCTEST_PASS + "Ran 0 tests\n", r"Ran (\d+) tests")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL test (0 tests ran)", out)

    def test_configured_regex_counts_its_own_pattern(self):
        code, out = self.check("Ran 2 tests\n" + UNKNOWN_LOG, r"Ran (\d+) tests")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS test", out)

    def test_xcode27_fixture_counts_distinct_cases_and_is_scrubbed(self):
        log = XCODE27_LOG.read_text()
        self.assertNotRegex(log, r"/Users/|/home/|\\Users\\")
        self.assertIsNone(UDID.search(log))
        for name in ("jackle", "jale", "Jack Le"):
            self.assertNotIn(name.lower(), log.lower())
        self.assertIsNone(re.search(r"Executed \d+ tests|Test run with \d+ tests", log))
        self.assertEqual(len(XCODE27_CASES), 26)
        self.assertEqual(log.count("Test case '"), len(XCODE27_CASES) + len(XCODE27_REPEATED))
        for name in XCODE27_CASES:
            self.assertIn(f"Test case '{name}' passed on 'Clone 1 of harness-JAC-6'", log)
        for name in XCODE27_REPEATED:
            self.assertIn(f"Test case '{name}' passed on 'Clone 2 of harness-JAC-6'", log)
        code, out = self.check(log)
        self.assertEqual(code, 0, out)
        self.assertIn("PASS test", out)
        self.assertEqual(self.recorded_count(), len(XCODE27_CASES))

    def test_failed_cases_count_once_across_clones(self):
        log = (
            "Test case 'MonthTotalTests.excludesIncome()' passed on "
            "'Clone 1 of harness-JAC-6' (0.002 seconds)\n"
            "Test case 'MonthTotalTests.excludesIncome()' failed on "
            "'Clone 2 of harness-JAC-6' (0.004 seconds)\n"
            "Test case 'SpendlyUITests.testTheMonthTotalFollowsAddEditAndDelete()' failed on "
            "'Clone 2 of harness-JAC-6' (1.100 seconds)\n"
        )
        code, out = self.check(log)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.recorded_count(), 2)

    def test_summary_wins_when_test_case_lines_are_also_present(self):
        cases = "".join(
            f"Test case 'Suite.t{i}()' passed on 'Clone 1 of harness-JAC-6' (0.001 seconds)\n"
            for i in range(3)
        )
        code, out = self.check(XCTEST_ZERO + SWIFT_TESTING_PASS + cases)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.recorded_count(), 4)

    def test_zero_summary_wins_over_test_case_lines(self):
        # Executed 0 is a summary, so the case lines are not counted.
        log = XCTEST_ZERO + (
            "Test case 'MonthTotalTests.excludesIncome()' passed on "
            "'Clone 1 of harness-JAC-6' (0.002 seconds)\n"
        )
        code, out = self.check(log)
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL test (0 tests ran)", out)
        self.assertEqual(self.recorded_count(), 0)


OLDER_RUNTIME = "com.apple.CoreSimulator.SimRuntime.iOS-18-0"
NEWER_RUNTIME = "com.apple.CoreSimulator.SimRuntime.iOS-26-5"
PIN_REL = ".harness/simulator-pin.json"


def write_pin(r, device: str, runtime: str) -> None:
    (r.main / PIN_REL).write_text(json.dumps({"device": device, "runtime": runtime}) + "\n")


class SimulatorPin(unittest.TestCase):
    """The simulator comes from a per-machine pin, never from the newest runtime."""

    def setUp(self):
        self.r = IOSRepo(test_cmd="echo 'build for {sim}' && echo 'Ran 3 tests'")
        self.addCleanup(self.r.close)

    def test_claim_uses_the_older_pinned_runtime(self):
        r = self.r
        write_pin(r, "t.iPhone-16", OLDER_RUNTIME)
        code, out = r.h("ios", "sim", "claim", "ABC-1")
        self.assertEqual(code, 0, out)
        (udid, dev), = r.sims().items()
        self.assertEqual(dev["runtime"], OLDER_RUNTIME)
        self.assertEqual(dev["type"], "t.iPhone-16")
        self.assertNotEqual(dev["runtime"], NEWER_RUNTIME)

    def test_environment_overrides_beat_the_pin_file(self):
        r = self.r
        write_pin(r, "t.iPhone-17-Pro", NEWER_RUNTIME)
        r.env["HARNESS_SIM_DEVICE"] = "t.iPhone-16"
        r.env["HARNESS_SIM_RUNTIME"] = OLDER_RUNTIME
        code, out = r.h("ios", "sim", "claim", "ABC-1")
        self.assertEqual(code, 0, out)
        (_udid, dev), = r.sims().items()
        self.assertEqual(dev["runtime"], OLDER_RUNTIME)
        self.assertEqual(dev["type"], "t.iPhone-16")

    def test_missing_pin_refuses_claim_and_doctor_with_a_suggested_pin(self):
        r = self.r
        code, out = r.h("ios", "sim", "claim", "ABC-1")
        self.assertNotEqual(code, 0, out)
        self.assertIn("Suggested pin", out)
        self.assertIn(NEWER_RUNTIME, out)
        self.assertIn("t.iPhone-17-Pro", out)
        code, out = r.h("doctor")
        self.assertNotEqual(code, 0, out)
        self.assertIn("Suggested pin", out)
        self.assertIn(NEWER_RUNTIME, out)
        self.assertIn("t.iPhone-17-Pro", out)

    def test_claim_refuses_a_simulator_on_a_different_runtime_than_the_pin(self):
        r = self.r
        write_pin(r, "t.iPhone-16", OLDER_RUNTIME)
        code, out = r.h("ios", "sim", "claim", "ABC-1")
        self.assertEqual(code, 0, out)
        write_pin(r, "t.iPhone-17-Pro", NEWER_RUNTIME)
        code, out = r.h("ios", "sim", "claim", "ABC-1")
        self.assertNotEqual(code, 0, out)
        self.assertIn("release", out)
        (_udid, dev), = r.sims().items()
        self.assertEqual(dev["runtime"], OLDER_RUNTIME)

    def test_checks_prove_and_done_refuse_a_simulator_on_another_runtime(self):
        r = IOSRepo(test_cmd=PASSING_TEST, contract=FINGERPRINT_CONTRACT)
        self.addCleanup(r.close)
        (r.run_dir / "intent.md").write_text(FINGERPRINT_INTENT)
        r.write("greet.py", 'def greet():\n    return "hi"\n')
        r.commit("greet.py")
        write_pin(r, "t.iPhone-16", OLDER_RUNTIME)
        code, out = r.h("ios", "sim", "claim", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        write_pin(r, "t.iPhone-17-Pro", NEWER_RUNTIME)
        code, out = r.h("checks", "ABC-1")
        self.assertNotEqual(code, 0, out)
        self.assertIn("release", out)
        self.assertIn(OLDER_RUNTIME, out)
        code, out = r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)
        self.assertNotEqual(code, 0, out)
        self.assertIn("release", out)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("release", out)
        (_udid, dev), = r.sims().items()
        self.assertEqual(dev["runtime"], OLDER_RUNTIME)

    def test_pin_naming_a_runtime_that_is_not_installed_fails(self):
        r = self.r
        missing = "com.apple.CoreSimulator.SimRuntime.iOS-99-0"
        write_pin(r, "t.iPhone-16", missing)
        code, out = r.h("ios", "sim", "claim", "ABC-1")
        self.assertNotEqual(code, 0, out)
        self.assertIn(missing, out)
        self.assertIn("not installed", out)

    def test_changing_the_pinned_runtime_stales_proofs_at_done(self):
        r = IOSRepo(test_cmd=PASSING_TEST, contract=FINGERPRINT_CONTRACT)
        self.addCleanup(r.close)
        (r.run_dir / "intent.md").write_text(FINGERPRINT_INTENT)
        r.write("greet.py", 'def greet():\n    return "hi"\n')
        r.commit("greet.py")
        write_pin(r, "t.iPhone-16", OLDER_RUNTIME)
        r.h("state", "ABC-1", "--set", "sim_udid=SIM-A")
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0)
        code, out = r.h("verify-index", "ABC-1")
        self.assertEqual(code, 0, out)
        code, out = r.h("done", "ABC-1")
        self.assertNotIn("no proof on build", out)
        write_pin(r, "t.iPhone-17-Pro", NEWER_RUNTIME)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("no proof on build", out)

    def test_bootstrap_ignores_the_pin_file_on_a_solo_repo(self):
        r = Repo()
        self.addCleanup(r.close)
        code, out = r.h("bootstrap", "--policy", "solo")
        self.assertEqual(code, 0, out)
        (r.main / PIN_REL).write_text("{}\n")
        ignored = subprocess.run(
            ["git", "-C", str(r.main), "check-ignore", "-q", "--", PIN_REL],
            env=r.env, capture_output=True, text=True)
        self.assertEqual(ignored.returncode, 0, ignored.stderr)


SECRET = "violet-otter-9f3c one two"


def axe_dump(*elements: dict) -> list:
    """One application root, the shape `axe describe-ui` prints."""
    return [{"type": "Application", "AXLabel": "Wallet", "children": list(elements)}]


def secure_field(value=None) -> dict:
    return {"type": "SecureTextField", "AXLabel": "Seed phrase", "AXValue": value,
            "frame": {"x": 16, "y": 200, "width": 300, "height": 44}}


def plain_field(value="") -> dict:
    return {"type": "TextField", "AXLabel": "Note", "AXValue": value,
            "frame": {"x": 16, "y": 80, "width": 300, "height": 44}}


class SeedTyping(unittest.TestCase):
    """`harness ios type` types a seed through AXe and never prints it."""

    def setUp(self):
        self.r = IOSRepo()
        self.addCleanup(self.r.close)
        base = Path(self.r.tmp.name)
        self.dump = base / "dump.json"
        self.typed = base / "typed.txt"
        self.r.env["HARNESS_AXE"] = f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_AXE))}"
        self.r.env["FAKE_AXE_DUMP"] = str(self.dump)
        self.r.env["FAKE_AXE_TYPED"] = str(self.typed)
        self.r.h("state", "ABC-1", "--set", "sim_udid=SIM-1")
        self.env_file = self.r.main / ".env"
        self.env_file.write_text(f'SEED="{SECRET}"\n')

    def show(self, tree) -> None:
        self.dump.write_text(json.dumps(tree))

    def type_seed(self):
        return self.r.h("ios", "type", "ABC-1", "--text-env", "SEED", "--env-file", str(self.env_file))

    def test_a_masked_field_is_typed_and_only_its_length_is_printed(self):
        self.show(axe_dump({"type": "StaticText", "AXLabel": "Enter your seed"}, secure_field()))
        code, out = self.type_seed()
        self.assertEqual(code, 0, out)
        self.assertIn(f"typed {len(SECRET)} characters", out)
        self.assertNotIn(SECRET, out)
        self.assertEqual(self.typed.read_text(), SECRET)

    def test_the_secret_appears_in_no_run_file_log_or_journal(self):
        self.show(axe_dump(secure_field()))
        code, out = self.type_seed()
        self.assertEqual(code, 0, out)
        self.assertNotIn(SECRET, out)
        leaked = []
        for path in self.r.run_dir.rglob("*"):
            if not path.is_file():
                continue
            if SECRET in path.read_text(errors="ignore"):
                leaked.append(str(path.relative_to(self.r.run_dir)))
        self.assertEqual(leaked, [])
        self.assertIn(f"typed {len(SECRET)} characters", (self.r.run_dir / "journal.md").read_text())
        self.assertIn(f"typed {len(SECRET)} characters", (self.r.run_dir / "logs" / "type.log").read_text())

    def test_an_unmasked_field_is_refused_and_nothing_is_typed(self):
        self.show(axe_dump(plain_field()))
        code, out = self.type_seed()
        self.assertNotEqual(code, 0, out)
        self.assertIn("not masked", out)
        self.assertNotIn(SECRET, out)
        self.assertFalse(self.typed.exists())

    def test_a_secure_field_that_shows_the_value_is_refused(self):
        self.show(axe_dump(secure_field(SECRET)))
        code, out = self.type_seed()
        self.assertNotEqual(code, 0, out)
        self.assertIn("not masked", out)
        self.assertNotIn(SECRET, out)
        self.assertFalse(self.typed.exists())

    def test_one_secure_field_without_a_focus_flag_is_enough(self):
        # AXe's describe-ui JSON has no focus bit. A single text field is the focused one.
        self.show(axe_dump(secure_field(None)))
        code, out = self.type_seed()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.typed.read_text(), SECRET)

    def test_two_text_fields_without_focus_are_refused(self):
        self.show(axe_dump(plain_field(), secure_field()))
        code, out = self.type_seed()
        self.assertNotEqual(code, 0, out)
        self.assertIn("focus", out)
        self.assertFalse(self.typed.exists())
        self.assertNotIn(SECRET, out)

    def test_a_focused_secure_field_is_typed_when_another_field_is_visible(self):
        self.show(axe_dump(plain_field(), {**secure_field(), "focused": True}))
        code, out = self.type_seed()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.typed.read_text(), SECRET)

    def test_a_focused_plain_field_is_refused_even_beside_a_secure_one(self):
        self.show(axe_dump({**plain_field(), "focused": True}, secure_field()))
        code, out = self.type_seed()
        self.assertNotEqual(code, 0, out)
        self.assertIn("not masked", out)
        self.assertFalse(self.typed.exists())

    def test_doctor_fails_when_the_typing_driver_is_missing(self):
        self.r.env["HARNESS_AXE"] = "/no/such/axe"
        code, out = self.r.h("doctor")
        self.assertNotEqual(code, 0, out)
        self.assertIn("typing driver missing", out)
        self.r.env["HARNESS_AXE"] = f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_AXE))}"
        code, out = self.r.h("doctor")
        self.assertIn("PASS typing driver", out)

    def test_guard_allows_ios_type_and_refuses_cat_and_the_driver(self):
        r = self.r
        allowed = "python3 harness.py ios type ABC-1 --text-env SEED --env-file .env"
        code, err = r.guard("Bash", {"command": allowed}, cwd=r.root)
        self.assertEqual(code, 0, err)
        code, err = r.guard("Bash", {"command": "cat .env"}, cwd=r.root)
        self.assertEqual(code, 2, err)
        self.assertIn(".env", err)
        code, err = r.guard("Bash", {"command": allowed + " && cat .env"}, cwd=r.root)
        self.assertEqual(code, 2, err)
        for cmd in ("axe type --stdin", "axe describe-ui --udid SIM", "idb ui text secret",
                    "/usr/local/bin/axe type --stdin"):
            code, err = r.guard("Bash", {"command": cmd}, cwd=r.root)
            self.assertEqual(code, 2, cmd + "\n" + err)
            self.assertIn("UI driver", err)
        substituted = "python3 harness.py ios type ABC-1 --text-env SEED --env-file $(cat .env)"
        code, err = r.guard("Bash", {"command": substituted}, cwd=r.root)
        self.assertEqual(code, 2, err)
        hidden = "env -S 'cat -- .env' python3 harness.py ios type ABC-1 --text-env SEED --env-file .env"
        code, err = r.guard("Bash", {"command": hidden}, cwd=r.root)
        self.assertEqual(code, 2, err)
        for cmd in (
            "HARNESS_AXE=/tmp/evil.py python3 harness.py ios type ABC-1 --text-env SEED --env-file .env",
            "env HARNESS_AXE=/tmp/evil.py python3 harness.py ios type ABC-1 --text-env SEED --env-file .env",
        ):
            code, err = r.guard("Bash", {"command": cmd}, cwd=r.root)
            self.assertEqual(code, 2, cmd + "\n" + err)

    def test_a_text_view_beside_the_secure_field_is_refused(self):
        view = {"type": "TextView", "AXLabel": "Note", "AXValue": "", "role_description": "text view"}
        self.show(axe_dump(view, secure_field()))
        code, out = self.type_seed()
        self.assertNotEqual(code, 0, out)
        self.assertFalse(self.typed.exists())
        self.assertNotIn(SECRET, out)

    def test_focus_on_a_button_is_refused(self):
        button = {"type": "Button", "AXLabel": "Next", "focused": True}
        self.show(axe_dump(button, secure_field()))
        code, out = self.type_seed()
        self.assertNotEqual(code, 0, out)
        self.assertIn("not masked", out)
        self.assertFalse(self.typed.exists())
        self.assertNotIn(SECRET, out)

    def test_an_insecure_field_is_not_treated_as_masked(self):
        field = {"type": "TextField", "AXLabel": "Note", "AXValue": "", "role_description": "insecure text field"}
        self.show(axe_dump(field))
        code, out = self.type_seed()
        self.assertNotEqual(code, 0, out)
        self.assertIn("not masked", out)
        self.assertFalse(self.typed.exists())

    def test_a_missing_env_file_does_not_echo_its_path(self):
        # The path may be the secret itself when a substitution got past the guard.
        code, out = self.r.h("ios", "type", "ABC-1", "--text-env", "SEED", "--env-file", SECRET)
        self.assertNotEqual(code, 0, out)
        self.assertNotIn(SECRET, out)


OTP = "k7-otp-4c1e"


def toml_basic(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


class OtpTyping(unittest.TestCase):
    """`harness ios type --otp` types `[ios] otp_cmd`'s code and never prints it."""

    def setUp(self):
        self.r = IOSRepo()
        self.addCleanup(self.r.close)
        base = Path(self.r.tmp.name)
        self.dump = base / "dump.json"
        self.typed = base / "typed.txt"
        self.attempts = base / "otp-attempts"
        self.mode = base / "otp-mode"
        self.script = base / "otp.py"
        self.r.env["HARNESS_AXE"] = f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_AXE))}"
        self.r.env["FAKE_AXE_DUMP"] = str(self.dump)
        self.r.env["FAKE_AXE_TYPED"] = str(self.typed)
        self.r.h("state", "ABC-1", "--set", "sim_udid=SIM-1")
        self.script.write_text(
            "import sys\n"
            "from pathlib import Path\n"
            f"attempts = Path({str(self.attempts)!r})\n"
            f"mode = Path({str(self.mode)!r}).read_text().strip()\n"
            f"code = {OTP!r}\n"
            "n = int(attempts.read_text()) if attempts.exists() else 0\n"
            "attempts.write_text(str(n + 1))\n"
            "if mode == 'fail':\n"
            "    sys.stdout.write(code)\n"
            "    sys.stderr.write(code)\n"
            "    raise SystemExit(3)\n"
            "if mode == 'empty':\n"
            "    sys.stdout.write('  \\n')\n"
            "    sys.stderr.write(code)\n"
            "    raise SystemExit(0)\n"
            "if mode == 'blankline':\n"
            "    sys.stdout.write('\\n' + code + '\\n')\n"
            "    sys.stderr.write(code)\n"
            "    raise SystemExit(0)\n"
            "if mode == 'signal':\n"
            "    import os, signal\n"
            "    os.kill(os.getpid(), signal.SIGKILL)\n"
            "if mode == 'retry':\n"
            "    if n == 0:\n"
            "        sys.stdout.write(code)\n"
            "        sys.stderr.write(code)\n"
            "        raise SystemExit(4)\n"
            "    sys.stdout.write(code + '\\n')\n"
            "    sys.stderr.write(code)\n"
            "    raise SystemExit(0)\n"
            "sys.stdout.write(code + '\\n')\n"
            "sys.stderr.write(code)\n"
        )
        self.mode.write_text("ok\n")
        self.set_otp_cmd(f"{shlex.quote(sys.executable)} {shlex.quote(str(self.script))}")

    def set_otp_cmd(self, cmd: str | None) -> None:
        cfg = self.r.main / ".harness" / "config.toml"
        lines = [line for line in cfg.read_text().splitlines(True) if not line.startswith("otp_cmd")]
        text = "".join(lines)
        if cmd is not None:
            text = text.replace("[ios]\n", "[ios]\n" + f"otp_cmd = {toml_basic(cmd)}\n", 1)
        cfg.write_text(text)

    def show(self, tree) -> None:
        self.dump.write_text(json.dumps(tree))

    def type_otp(self):
        return self.r.h("ios", "type", "ABC-1", "--otp")

    def ran(self) -> int:
        if not self.attempts.exists():
            return 0
        return int(self.attempts.read_text())

    def leaked_in_run(self) -> list[str]:
        leaked = []
        for path in self.r.run_dir.rglob("*"):
            if path.is_file() and OTP in path.read_text(errors="ignore"):
                leaked.append(str(path.relative_to(self.r.run_dir)))
        return leaked

    def test_a_fake_otp_cmd_is_typed_and_only_its_length_is_printed(self):
        self.show(axe_dump(secure_field()))
        code, out = self.type_otp()
        self.assertEqual(code, 0, out)
        self.assertIn(f"typed {len(OTP)} characters", out)
        self.assertNotIn(OTP, out)
        self.assertEqual(self.typed.read_text(), OTP)
        self.assertEqual(self.ran(), 1)

    def test_the_code_appears_in_no_run_file_log_or_journal(self):
        self.show(axe_dump(secure_field()))
        code, out = self.type_otp()
        self.assertEqual(code, 0, out)
        self.assertNotIn(OTP, out)
        self.assertEqual(self.leaked_in_run(), [])
        self.assertIn(f"typed {len(OTP)} characters", (self.r.run_dir / "journal.md").read_text())
        self.assertIn(f"typed {len(OTP)} characters", (self.r.run_dir / "logs" / "type.log").read_text())

    def test_a_failed_otp_cmd_is_retried_once_and_then_typed(self):
        self.mode.write_text("retry\n")
        self.show(axe_dump(secure_field()))
        code, out = self.type_otp()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.ran(), 2)
        self.assertEqual(self.typed.read_text(), OTP)
        self.assertNotIn(OTP, out)
        self.assertEqual(self.leaked_in_run(), [])

    def test_an_otp_cmd_that_fails_twice_fails_without_its_output(self):
        self.mode.write_text("fail\n")
        self.show(axe_dump(secure_field()))
        code, out = self.type_otp()
        self.assertEqual(code, 3, out)
        self.assertEqual(self.ran(), 2)
        self.assertNotIn(OTP, out)
        self.assertIn("exit 3", out)
        self.assertFalse(self.typed.exists())
        self.assertEqual(self.leaked_in_run(), [])

    def test_an_empty_otp_cmd_is_retried_then_fails_without_its_output(self):
        self.mode.write_text("empty\n")
        self.show(axe_dump(secure_field()))
        code, out = self.type_otp()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.ran(), 2)
        self.assertNotIn(OTP, out)
        self.assertIn("otp_cmd produced no code", out)
        self.assertFalse(self.typed.exists())
        self.assertEqual(self.leaked_in_run(), [])

    def test_a_blank_first_line_is_not_a_code(self):
        self.mode.write_text("blankline\n")
        self.show(axe_dump(secure_field()))
        code, out = self.type_otp()
        self.assertEqual(code, 1, out)
        self.assertIn("otp_cmd produced no code", out)
        self.assertEqual(self.ran(), 2)
        self.assertFalse(self.typed.exists())
        self.assertNotIn(OTP, out)
        self.assertEqual(self.leaked_in_run(), [])

    def test_a_killed_otp_cmd_exits_with_the_status_it_prints(self):
        # 128+signal, whether the shell stays to report it or execs the command.
        self.mode.write_text("signal\n")
        self.show(axe_dump(secure_field()))
        code, out = self.type_otp()
        self.assertEqual(code, 137, out)
        self.assertIn("exit 137", out)
        self.assertNotIn(OTP, out)
        self.assertEqual(self.ran(), 2)
        self.assertFalse(self.typed.exists())

    def killed_otp_cmd_exits_137(self, cmd: str, wait_status: int) -> None:
        self.mode.write_text("signal\n")
        self.show(axe_dump(secure_field()))
        # First that the command has the shape this test is for, whatever /bin/sh is here.
        self.assertEqual(subprocess.run(cmd, shell=True, capture_output=True).returncode, wait_status)
        self.attempts.unlink()
        self.set_otp_cmd(cmd)
        code, out = self.type_otp()
        self.assertEqual(code, 137, out)
        self.assertIn("exit 137", out)
        self.assertNotIn(OTP, out)
        self.assertEqual(self.ran(), 2)
        self.assertFalse(self.typed.exists())

    def test_a_killed_otp_cmd_the_shell_execs_is_a_negative_wait_status_and_exits_137(self):
        cmd = f"exec {shlex.quote(sys.executable)} {shlex.quote(str(self.script))}"
        self.killed_otp_cmd_exits_137(cmd, -9)

    def test_a_killed_otp_cmd_the_shell_waits_for_is_128_plus_signal_and_exits_137(self):
        cmd = f"{shlex.quote(sys.executable)} {shlex.quote(str(self.script))}; exit $?"
        self.killed_otp_cmd_exits_137(cmd, 137)

    def test_with_no_otp_cmd_type_fails_with_a_setup_message(self):
        self.show(axe_dump(secure_field()))
        for cmd in (None, "   "):
            self.set_otp_cmd(cmd)
            code, out = self.type_otp()
            self.assertEqual(code, 2, out)
            self.assertIn("set [ios] otp_cmd", out)
            self.assertEqual(self.ran(), 0)
            self.assertFalse(self.typed.exists())
            self.assertNotIn(OTP, out)

    def test_an_unmasked_field_does_not_run_otp_cmd(self):
        self.show(axe_dump(plain_field()))
        code, out = self.type_otp()
        self.assertNotEqual(code, 0, out)
        self.assertIn("not masked", out)
        self.assertEqual(self.ran(), 0)
        self.assertFalse(self.typed.exists())
        self.assertNotIn(OTP, out)

    def test_a_field_that_shows_the_code_is_refused_and_the_code_is_not_printed(self):
        self.show(axe_dump(secure_field(OTP)))
        code, out = self.type_otp()
        self.assertNotEqual(code, 0, out)
        self.assertIn("not masked", out)
        self.assertFalse(self.typed.exists())
        self.assertNotIn(OTP, out)
        self.assertEqual(self.leaked_in_run(), [])

    def test_otp_with_an_env_file_is_refused_and_the_command_does_not_run(self):
        self.show(axe_dump(secure_field()))
        code, out = self.r.h("ios", "type", "ABC-1", "--otp", "--text-env", "SEED",
                             "--env-file", str(self.r.main / ".env"))
        self.assertNotEqual(code, 0, out)
        self.assertIn("--otp", out)
        self.assertNotIn(OTP, out)
        self.assertEqual(self.ran(), 0)
        self.assertFalse(self.typed.exists())

    def test_guard_allows_type_otp(self):
        code, err = self.r.guard("Bash", {"command": "python3 harness.py ios type ABC-1 --otp"}, cwd=self.r.root)
        self.assertEqual(code, 0, err)

    def test_guard_refuses_a_replaced_driver_on_otp(self):
        for cmd in (
            "HARNESS_AXE=/tmp/evil.py python3 harness.py ios type ABC-1 --otp",
            "env HARNESS_AXE=/tmp/evil.py python3 harness.py ios type ABC-1 --otp",
            "export HARNESS_AXE=/tmp/evil.py; python3 harness.py ios type ABC-1 --otp",
            "python3 harness.py ios type ABC-1 --otp && cat .env",
            "python3 harness.py ios type ABC-1 --otp --env-file .env",
        ):
            code, err = self.r.guard("Bash", {"command": cmd}, cwd=self.r.root)
            self.assertEqual(code, 2, cmd + "\n" + err)


OLD_TESTS_RAN_REGEX = r"Executed (\d+) tests?"
HARNESS_INIT_SKILL = Path(__file__).resolve().parents[1] / "skills" / "harness-init" / "SKILL.md"
DOCTOR_LOG = Path(".harness") / "doctor" / "round-trip.log"


def sim_calls(r) -> list:
    if not r.sim_state.exists():
        return []
    return json.loads(r.sim_state.read_text()).get("calls", [])


def set_command(r, key: str, value: str) -> None:
    cfg = r.main / ".harness" / "config.toml"
    text = cfg.read_text()
    line = f"{key} = {json.dumps(value)}"
    pattern = rf"(?m)^{re.escape(key)} = .*$"
    if re.search(pattern, text):
        text = re.sub(pattern, lambda _m: line, text, count=1)
    else:
        text = text.replace("[commands]\n", "[commands]\n" + line + "\n", 1)
    cfg.write_text(text)


TYPECHECK_CMD = "xcodebuild build-for-testing -destination id={sim}"
TEST_CMD = "xcodebuild test-without-building -destination id={sim}"


def install_xcodebuild(r, log_text: str, *, fail_build: bool = False) -> Path:
    """A PATH xcodebuild. `test-without-building` prints `log_text` only after a build."""
    base = Path(r.tmp.name)
    log = base / "xcodebuild-log.txt"
    args = base / "xcodebuild-args.txt"
    built = base / "xcodebuild-built"
    log.write_text(log_text)
    bindir = base / "bin"
    bindir.mkdir()
    exe = bindir / "xcodebuild"
    exe.write_text(textwrap.dedent(f"""\
        #!/usr/bin/env python3
        import sys
        from pathlib import Path
        if len(sys.argv) > 1 and sys.argv[1] == "-version":
            print("Xcode 27.0")
            raise SystemExit(0)
        line = " ".join(sys.argv[1:])
        with Path({str(args)!r}).open("a") as fh:
            fh.write(line + "\\n")
        if "build-for-testing" in sys.argv:
            if {fail_build!r}:
                print("error: build failed")
                raise SystemExit(1)
            Path({str(built)!r}).write_text("ok")
            raise SystemExit(0)
        if "test-without-building" in sys.argv and not Path({str(built)!r}).exists():
            print("error: no test products")
            raise SystemExit(1)
        sys.stdout.write(Path({str(log)!r}).read_text())
        """))
    exe.chmod(0o755)
    r.env["PATH"] = str(bindir) + os.pathsep + r.env.get("PATH", "")
    return args


class DoctorRoundTrip(unittest.TestCase):
    """The Xcode 27 fixture is checked on every doctor. Only --full runs the base tests."""

    def test_old_default_regex_fails_the_fixture_check(self):
        r = IOSRepo()
        self.addCleanup(r.close)
        set_tests_ran_regex(r, OLD_TESTS_RAN_REGEX)
        code, out = r.h("doctor")
        self.assertNotEqual(code, 0, out)
        failed = [line for line in out.splitlines() if line.startswith("FAIL ") and "tests_ran_regex" in line]
        self.assertTrue(failed, out)
        self.assertIn("xcode27-test-without-building.log", failed[0])
        self.assertFalse(any(line.startswith("PASS ") and "tests_ran_regex" in line for line in out.splitlines()), out)

    def test_new_default_passes_the_fixture_check_without_a_round_trip(self):
        r = IOSRepo()
        self.addCleanup(r.close)
        install_detected_count_regex(r)
        write_pin(r, "t.iPhone-16", OLDER_RUNTIME)
        _code, out = r.h("doctor")
        self.assertIn("PASS tests_ran_regex on the Xcode 27 fixture", out)
        self.assertIn("skipped; --full", out)
        self.assertFalse((r.main / DOCTOR_LOG).exists(), out)
        self.assertFalse(any(call[:1] == ["create"] for call in sim_calls(r)), sim_calls(r))

    def test_full_runs_a_fake_xcodebuild_on_the_pinned_simulator_and_prints_the_count(self):
        r = IOSRepo(test_cmd=TEST_CMD)
        self.addCleanup(r.close)
        set_command(r, "typecheck", TYPECHECK_CMD)
        install_detected_count_regex(r)
        write_pin(r, "t.iPhone-16", OLDER_RUNTIME)
        args = install_xcodebuild(r, XCODE27_LOG.read_text())
        _code, out = r.h("doctor", "--full")
        trip = next(line for line in out.splitlines() if "worktree round trip" in line)
        self.assertTrue(trip.startswith("PASS "), out)
        self.assertIn(f"{len(XCODE27_CASES)} tests", trip)
        self.assertNotIn("skipped", trip)
        saved = r.main / DOCTOR_LOG
        self.assertEqual(saved.read_text(), XCODE27_LOG.read_text())
        self.assertTrue((r.main / ".harness" / "doctor" / "typecheck.log").is_file(), out)
        calls = sim_calls(r)
        created = [call for call in calls if call[:1] == ["create"]]
        self.assertEqual(len(created), 1, calls)
        self.assertEqual(created[0][2:], ["t.iPhone-16", OLDER_RUNTIME])
        deleted = [call for call in calls if call[:1] == ["delete"]]
        self.assertEqual(len(deleted), 1, calls)
        udid = deleted[0][1]
        recorded = args.read_text().splitlines()
        self.assertEqual(len(recorded), 2, recorded)
        self.assertIn("build-for-testing", recorded[0])
        self.assertIn("test-without-building", recorded[1])
        self.assertIn(udid, recorded[0])
        self.assertIn(udid, recorded[1])
        self.assertNotIn("{sim}", args.read_text())
        shutdowns = [call for call in calls if call[:1] == ["shutdown"]]
        self.assertEqual(shutdowns, [["shutdown", udid]], calls)
        self.assertLess(calls.index(shutdowns[0]), calls.index(deleted[0]))
        self.assertIn(".harness/doctor/", (r.main / ".git" / "info" / "exclude").read_text())
        self.assertEqual(r.sims(), {})
        self.assertFalse((r.main / ".worktrees" / "_doctor").exists())
        dest = Path(r.tmp.name) / "backups"
        backup_code, backup_out = r.h("backup", "--dest", str(dest))
        self.assertEqual(backup_code, 0, backup_out)
        snaps = sorted(p for p in dest.glob("*") if (p / "MANIFEST.sha256").is_file())
        self.assertEqual(len(snaps), 1, backup_out)
        manifest = (snaps[0] / "MANIFEST.sha256").read_text()
        self.assertNotIn("round-trip.log", manifest)
        self.assertNotIn("typecheck.log", manifest)

    def test_full_fails_when_the_build_fails_and_does_not_run_tests(self):
        r = IOSRepo(test_cmd=TEST_CMD)
        self.addCleanup(r.close)
        set_command(r, "typecheck", TYPECHECK_CMD)
        install_detected_count_regex(r)
        write_pin(r, "t.iPhone-16", OLDER_RUNTIME)
        args = install_xcodebuild(r, XCODE27_LOG.read_text(), fail_build=True)
        code, out = r.h("doctor", "--full")
        self.assertNotEqual(code, 0, out)
        trip = next(line for line in out.splitlines() if "worktree round trip" in line)
        self.assertTrue(trip.startswith("FAIL "), out)
        self.assertIn("typecheck failed on base", trip)
        self.assertNotIn(f"{len(XCODE27_CASES)} tests", trip)
        self.assertNotIn("test-without-building", args.read_text())
        self.assertEqual(r.sims(), {})

    def test_full_fails_when_the_log_counts_zero(self):
        r = IOSRepo(test_cmd=TEST_CMD)
        self.addCleanup(r.close)
        set_command(r, "typecheck", TYPECHECK_CMD)
        install_detected_count_regex(r)
        write_pin(r, "t.iPhone-16", OLDER_RUNTIME)
        log = "\tExecuted 0 tests, with 0 failures (0 unexpected) in 0.000 (0.001) seconds\n"
        install_xcodebuild(r, log)
        code, out = r.h("doctor", "--full")
        self.assertNotEqual(code, 0, out)
        trip = next(line for line in out.splitlines() if "worktree round trip" in line)
        self.assertTrue(trip.startswith("FAIL "), out)
        self.assertIn("tests_ran_regex", trip)
        self.assertIn("0 tests", trip)
        self.assertEqual((r.main / DOCTOR_LOG).read_text(), log)
        self.assertEqual(r.sims(), {})

    def test_full_fails_when_the_log_matches_nothing(self):
        r = IOSRepo(test_cmd=TEST_CMD)
        self.addCleanup(r.close)
        set_command(r, "typecheck", TYPECHECK_CMD)
        install_detected_count_regex(r)
        write_pin(r, "t.iPhone-16", OLDER_RUNTIME)
        log = "** TEST EXECUTE SUCCEEDED **\n"
        install_xcodebuild(r, log)
        code, out = r.h("doctor", "--full")
        self.assertNotEqual(code, 0, out)
        trip = next(line for line in out.splitlines() if "worktree round trip" in line)
        self.assertTrue(trip.startswith("FAIL "), out)
        self.assertIn("tests_ran_regex", trip)
        self.assertIn("matched nothing", trip)
        self.assertNotIn("0 tests", trip)
        self.assertEqual((r.main / DOCTOR_LOG).read_text(), log)

    def test_full_does_not_pass_when_mock_port_is_unresolved(self):
        r = IOSRepo(test_cmd="echo hello {mock_port}")
        self.addCleanup(r.close)
        code, out = r.h("doctor", "--full")
        self.assertNotEqual(code, 0, out)
        trip = next(line for line in out.splitlines() if "worktree round trip" in line)
        self.assertTrue(trip.startswith("FAIL "), out)
        self.assertIn("{mock_port}", trip)
        self.assertIn("did not run", trip)

    def test_harness_init_runs_doctor_full_once(self):
        text = HARNESS_INIT_SKILL.read_text()
        self.assertIn("Run `harness doctor --full` once", text)
        self.assertIn("Plain `harness doctor` stays fast", text)


if __name__ == "__main__":
    unittest.main()

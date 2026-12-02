"""API adapter: opt-in load path, bootstrap accept, port-ledgered per-run server."""
from __future__ import annotations

import json
import shlex
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from support import HARNESS, Repo

sys.path.insert(0, str(HARNESS.parent))
from adapters import api  # noqa: E402

FAKE_SERVER = Path(__file__).resolve().parent / "fake_api_server.py"
API_CONFIG = f"""
[adapter]
name = "api"

[api]
server = "{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_SERVER))} --port {{port}}"
"""


class ApiRepo(Repo):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        cfg = self.main / ".harness" / "config.toml"
        cfg.write_text(cfg.read_text().replace("[repo]", API_CONFIG + "\n[repo]"))
        self.h("init", "ABC-1")


class Detect(unittest.TestCase):
    def test_openapi_marker_sets_api_stack(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "openapi.yaml").write_text("openapi: 3.0.0\n")
            (root / "package.json").write_text(json.dumps({
                "scripts": {"test": "vitest run", "dev": "node server.js"}}))
            (root / "pnpm-lock.yaml").write_text("")
            found = api.detect(root)
        self.assertEqual(found["stack"], "api")
        self.assertEqual(found["test"], "pnpm test")
        self.assertEqual(found["runner"], "vitest")

    def test_non_api_repo_falls_back_to_generic(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "go.mod").write_text("module x\n")
            self.assertEqual(api.detect(Path(d))["stack"], "go")


class BootstrapAccept(unittest.TestCase):
    def test_bootstrap_accepts_adapter_api(self):
        r = Repo()
        self.addCleanup(r.close)
        code, out = r.h("bootstrap", "--policy", "solo", "--adapter", "api")
        self.assertEqual(code, 0, out)
        cfg = (r.main / ".harness" / "config.toml").read_text()
        self.assertIn('name = "api"', cfg)

    def test_inspect_lists_api_markers(self):
        r = Repo(files={"openapi.yaml": "openapi: 3.0.0\n"})
        self.addCleanup(r.close)
        code, out = r.h("inspect")
        self.assertEqual(code, 0, out)
        facts = json.loads(out)
        self.assertIn("openapi.yaml", facts["api_markers"])


class PortLedger(unittest.TestCase):
    def setUp(self):
        self.r = ApiRepo()
        self.addCleanup(self.r.close)

    def ledger(self):
        path = self.r.main / ".harness" / "ports.ledger"
        if not path.exists():
            return []
        return [line.split("\t") for line in path.read_text().splitlines() if line.strip()]

    def test_start_claims_ledger_port_and_stop_kills_server(self):
        r = self.r
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("SERVER up", out)
        rows = self.ledger()
        self.assertEqual(len(rows), 1)
        port = rows[0][0]
        self.assertTrue(port.isdigit())
        self.assertGreaterEqual(int(port), api.BASE_PORT)
        code, port_state = r.h("state", "ABC-1", "--get", "api_port")
        self.assertEqual(code, 0, port_state)
        self.assertEqual(port_state.strip(), port)
        status = r.h("api", "server", "status", "ABC-1")[1]
        self.assertIn("SERVER up", status)
        self.assertIn(f"port={port}", status)
        code, out = r.h("api", "server", "stop", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("STOPPED", out)
        self.assertIn("SERVER down", r.h("api", "server", "status", "ABC-1")[1])
        # ledger keeps the binding so resume can reclaim
        self.assertEqual(self.ledger()[0][0], port)

    def test_resume_reclaims_same_port(self):
        r = self.r
        self.assertEqual(r.h("api", "server", "start", "ABC-1")[0], 0)
        port = self.ledger()[0][0]
        self.assertEqual(r.h("api", "server", "stop", "ABC-1")[0], 0)
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn(f"port={port}", out)
        self.assertEqual(self.ledger()[0][0], port)

    def test_two_runs_claim_different_ports(self):
        r = self.r
        (r.main / "tickets" / "ABC-2.md").write_text(
            "# ABC-2\n## Goal\nx\n## Acceptance\n1. y\n## Open\nnone\n")
        self.assertEqual(r.h("init", "ABC-2")[0], 0)
        self.assertEqual(r.h("api", "server", "start", "ABC-1")[0], 0)
        self.assertEqual(r.h("api", "server", "start", "ABC-2")[0], 0)
        ports = {row[0] for row in self.ledger()}
        self.assertEqual(len(ports), 2, self.ledger())
        r.h("api", "server", "stop", "ABC-1")
        r.h("api", "server", "stop", "ABC-2")

    def test_concurrent_claims_get_distinct_ports(self):
        r = self.r
        (r.main / "tickets" / "ABC-2.md").write_text(
            "# ABC-2\n## Goal\nx\n## Acceptance\n1. y\n## Open\nnone\n")
        self.assertEqual(r.h("init", "ABC-2")[0], 0)
        results = []

        def start(key):
            results.append(r.h("api", "server", "start", key))

        t1 = threading.Thread(target=start, args=("ABC-1",))
        t2 = threading.Thread(target=start, args=("ABC-2",))
        t1.start()
        t2.start()
        t1.join(timeout=30)
        t2.join(timeout=30)
        self.assertTrue(all(code == 0 for code, _ in results), results)
        ports = {row[0] for row in self.ledger()}
        self.assertEqual(len(ports), 2, self.ledger())
        r.h("api", "server", "stop", "ABC-1")
        r.h("api", "server", "stop", "ABC-2")


class GenericUnchanged(unittest.TestCase):
    def test_generic_detect_still_works(self):
        r = Repo(files={"go.mod": "module x\n"})
        self.addCleanup(r.close)
        code, out = r.h("detect")
        self.assertEqual(code, 0, out)
        self.assertIn("go test", out)


class SecretsNoRead(unittest.TestCase):
    """API runs: secrets reach the worktree by script copy; the model never Reads them."""

    def test_bootstrap_api_wires_untracked_secrets_into_copy_and_deny(self):
        r = Repo()
        self.addCleanup(r.close)
        (r.main / ".env").write_text("API_TOKEN=dev-secret-value\n")
        code, out = r.h("bootstrap", "--policy", "solo", "--adapter", "api")
        self.assertEqual(code, 0, out)
        cfg = (r.main / ".harness" / "config.toml").read_text()
        self.assertIn('name = "api"', cfg)
        self.assertRegex(cfg, r'copy\s*=\s*\[.*\.env')
        deny = json.loads((r.main / ".claude" / "settings.json").read_text())["permissions"]["deny"]
        self.assertIn("Read(**/.env)", deny)
        self.assertIn("Read(**/.dev.vars)", deny)

    def test_api_init_copies_secrets_without_model_read(self):
        r = Repo()
        self.addCleanup(r.close)
        (r.main / ".env").write_text("API_TOKEN=dev-secret-value\n")
        self.assertEqual(r.h("bootstrap", "--policy", "solo", "--adapter", "api")[0], 0)
        # keep the fake server so ApiRepo-style runs stay startable later if needed
        cfg_path = r.main / ".harness" / "config.toml"
        text = cfg_path.read_text()
        if "[api]" not in text:
            cfg_path.write_text(text.replace(
                'name = "api"',
                f'name = "api"\n\n[api]\nserver = "{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_SERVER))} --port {{port}}"',
            ))
        code, out = r.h("init", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("COPIED .env", out)
        self.assertEqual((r.root / ".env").read_text(), "API_TOKEN=dev-secret-value\n")

    def test_guard_still_blocks_secret_reads_on_api_runs(self):
        r = ApiRepo()
        self.addCleanup(r.close)
        (r.main / ".env").write_text("API_TOKEN=dev-secret-value\n")
        (r.root / ".env").write_text("API_TOKEN=dev-secret-value\n")
        blocked, err = r.guard("Read", {"file_path": str(r.root / ".env")}, cwd=r.root)
        self.assertTrue(blocked)
        self.assertIn("secret", err.lower())
        blocked, err = r.guard("Edit", {"file_path": str(r.root / ".env"), "old_string": "x", "new_string": "y"}, cwd=r.root)
        self.assertTrue(blocked)
        blocked, err = r.guard("Bash", {"command": "cat .env"}, cwd=r.root)
        self.assertTrue(blocked)
        blocked, err = r.guard("Bash", {"command": "grep TOKEN .env"}, cwd=r.root)
        self.assertTrue(blocked)
        # script copy remains allowed — policy stays "copy, never read"
        blocked, _ = r.guard("Bash", {"command": "cp .env .worktrees/ABC-1/.env"}, cwd=r.main)
        self.assertFalse(blocked)

    def test_doctor_flags_api_secret_not_on_copy_list(self):
        r = Repo()
        self.addCleanup(r.close)
        (r.main / ".env").write_text("API_TOKEN=dev-secret-value\n")
        # opt in to api but leave copy empty on purpose
        code, out = r.h(
            "bootstrap", "--policy", "solo", "--adapter", "api", "--copy",
            "--set", f"api.server={sys.executable} {FAKE_SERVER} --port {{port}}",
        )
        self.assertEqual(code, 0, out)
        code, out = r.h("doctor")
        self.assertEqual(code, 1, out)
        self.assertIn("worktree.copy", out)
        self.assertIn(".env", out)


if __name__ == "__main__":
    unittest.main()

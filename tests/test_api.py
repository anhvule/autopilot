"""API adapter: opt-in load path, bootstrap accept, port-ledgered per-run server."""
from __future__ import annotations

import json
import shlex
import socket
import subprocess
import sys
import tempfile
import threading
import tomllib
import unittest
import urllib.request
from pathlib import Path

from support import CONTRACT, HARNESS, REPO_REALITY, Repo, remembered
from test_harness import INTENT, PASSING_TEST, PR_BODY

sys.path.insert(0, str(HARNESS.parent))
from adapters import api  # noqa: E402
import core  # noqa: E402

FAKE_SERVER = Path(__file__).resolve().parent / "fake_api_server.py"
TOKEN = "super-secret-token-xyz-do-not-leak"
API_CONFIG = f"""
[adapter]
name = "api"

[api]
server = "{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_SERVER))} --port {{port}} --echo-auth --require-auth"
redact_env = ["API_BEARER_TOKEN"]
"""

INTENT_API = """\
# ABC-1 intent

## Acceptance
- A1 [api] GET / returns ok with auth
"""


def _localhost_cmd() -> str:
    """Prove/check command: hit the run's {port} with a bearer token (expanded by harness)."""
    # Double braces survive f-string for the harness {port} placeholder.
    return (
        f"{shlex.quote(sys.executable)} -c "
        f"\"import os,urllib.request;"
        f"t=os.environ['API_BEARER_TOKEN'];"
        f"r=urllib.request.Request('http://127.0.0.1:{{port}}/',headers={{'Authorization':'Bearer '+t}});"
        f"print(urllib.request.urlopen(r).read().decode());"
        f"print('Ran 1 tests')\""
    )


class ApiRepo(Repo):
    def __init__(self, **kwargs):
        kwargs.setdefault("test_cmd", _localhost_cmd())
        super().__init__(**kwargs)
        self.env = {**self.env, "API_BEARER_TOKEN": TOKEN}
        self.started()

    @remembered
    def started(self):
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

    def test_the_fake_server_ends_on_a_stop_signal(self):
        """One that only SIGKILL ends keeps its port after the suite, and the next suite's API tests then fail."""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        p = subprocess.Popen([sys.executable, str(FAKE_SERVER), "--port", str(port)], stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.kill)
        self.assertIn("ready", p.stdout.readline())
        # It says ready just before it handles signals. One answered call shows that it does.
        urllib.request.urlopen(f"http://127.0.0.1:{port}/openapi.json").close()
        p.terminate()
        self.assertEqual(p.wait(timeout=10), 0)

    def test_resume_reclaims_same_port(self):
        r = self.r
        self.addCleanup(r.h, "api", "server", "stop", "ABC-1")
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
            "# ABC-2\n## Goal\nx\n## Acceptance\n1. y\n## Open\nnone\n\n" + REPO_REALITY)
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
            "# ABC-2\n## Goal\nx\n## Acceptance\n1. y\n## Open\nnone\n\n" + REPO_REALITY)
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


class SecretsNoRead(unittest.TestCase):
    """API runs: secrets reach the worktree by script copy; the model never Reads them."""

    def test_bootstrap_wires_only_real_secret_files_into_copy(self):
        r = Repo()
        self.addCleanup(r.close)
        (r.main / ".env").write_text("API_TOKEN=dev-secret-value\n")
        (r.main / ".env.example").write_text("API_TOKEN=\n")
        code, out = r.h("bootstrap", "--policy", "solo", "--adapter", "api")
        self.assertEqual(code, 0, out)
        cfg = tomllib.loads((r.main / ".harness" / "config.toml").read_text())
        self.assertEqual(cfg["adapter"]["name"], "api")
        self.assertEqual(cfg["worktree"]["copy"], [".env"])
        deny = json.loads((r.main / ".claude" / "settings.json").read_text())["permissions"]["deny"]
        self.assertIn("Read(**/.env)", deny)
        self.assertIn("Read(**/.dev.vars)", deny)

    def test_api_init_copies_secrets_without_model_read(self):
        r = Repo()
        self.addCleanup(r.close)
        (r.main / ".env").write_text("API_TOKEN=dev-secret-value\n")
        self.assertEqual(r.h("bootstrap", "--policy", "solo", "--adapter", "api")[0], 0)
        code, out = r.h("init", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("COPIED .env", out)
        self.assertNotIn("dev-secret-value", out)
        self.assertEqual((r.root / ".env").read_text(), "API_TOKEN=dev-secret-value\n")
        # info/exclude backstop: the copied file must not be stageable from the worktree
        add = subprocess.run(
            ["git", "-C", str(r.root), "add", ".env"],
            env=r.env, capture_output=True, text=True,
        )
        self.assertNotEqual(add.returncode, 0, add.stderr)
        staged = subprocess.run(
            ["git", "-C", str(r.root), "diff", "--cached", "--name-only"],
            env=r.env, capture_output=True, text=True, check=True,
        )
        self.assertNotIn(".env", staged.stdout)

    def test_guard_still_blocks_secret_reads_and_edits_on_api_runs(self):
        r = ApiRepo()
        self.addCleanup(r.close)
        (r.main / ".env").write_text("API_TOKEN=dev-secret-value\n")
        (r.root / ".env").write_text("API_TOKEN=dev-secret-value\n")
        code, err = r.guard("Read", {"file_path": str(r.root / ".env")}, cwd=r.root)
        self.assertEqual(code, 2, err)
        self.assertIn("secret", err.lower())
        code, err = r.guard(
            "Edit",
            {"file_path": str(r.root / ".env"), "old_string": "x", "new_string": "y"},
            cwd=r.root,
        )
        self.assertEqual(code, 2, err)
        code, err = r.guard("Bash", {"command": "cat .env"}, cwd=r.root)
        self.assertEqual(code, 2, err)
        code, err = r.guard("Bash", {"command": "grep TOKEN .env"}, cwd=r.root)
        self.assertEqual(code, 2, err)
        # script copy remains allowed — policy stays "copy, never read"
        code, err = r.guard("Bash", {"command": "cp .env .worktrees/ABC-1/.env"}, cwd=r.main)
        self.assertEqual(code, 0, err)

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

    def test_doctor_reports_missing_port_placeholder(self):
        r = Repo()
        self.addCleanup(r.close)
        code, out = r.h("bootstrap", "--policy", "solo", "--adapter", "api")
        self.assertEqual(code, 0, out)
        code, out = r.h("doctor")
        self.assertEqual(code, 1, out)
        self.assertIn("{port}", out)
        self.assertNotIn("not callable", out)

    def test_bootstrap_wires_configured_secret_patterns(self):
        r = Repo()
        self.addCleanup(r.close)
        (r.main / "credentials.json").write_text('{"token":"dev-secret-value"}\n')
        cfg_path = r.main / ".harness" / "config.toml"
        cfg_path.write_text(cfg_path.read_text() + '\n[secrets]\npatterns = ["credentials.json"]\n')
        code, out = r.h("bootstrap", "--policy", "solo", "--adapter", "api")
        self.assertEqual(code, 0, out)
        self.assertNotIn("dev-secret-value", out)
        cfg = tomllib.loads(cfg_path.read_text())
        self.assertEqual(cfg["worktree"]["copy"], ["credentials.json"])

    def test_bootstrap_skips_tracked_secret_files(self):
        r = Repo()
        self.addCleanup(r.close)
        (r.main / "public.pem").write_text("not-a-real-key\n")
        r.sh("git", "add", "public.pem")
        r.sh("git", "commit", "-q", "-m", "track pem")
        r.sh("git", "push", "-q", "origin", "main")
        code, out = r.h("bootstrap", "--policy", "solo", "--adapter", "api")
        self.assertEqual(code, 0, out)
        cfg = tomllib.loads((r.main / ".harness" / "config.toml").read_text())
        self.assertEqual(cfg["worktree"]["copy"], [])

    def test_doctor_flags_unignored_secret_and_passes_once_base_ignores_it(self):
        r = Repo()
        self.addCleanup(r.close)
        (r.main / ".env").write_text("API_TOKEN=dev-secret-value\n")
        server = f"api.server={sys.executable} {FAKE_SERVER} --port {{port}}"
        code, out = r.h("bootstrap", "--policy", "solo", "--adapter", "api", "--set", server)
        self.assertEqual(code, 0, out)
        self.assertNotIn("dev-secret-value", out)
        code, out = r.h("doctor")
        self.assertEqual(code, 1, out)
        self.assertIn("gitignore", out.lower())
        self.assertNotIn("dev-secret-value", out)
        (r.main / ".gitignore").write_text(".env\n")
        r.sh("git", "add", ".gitignore")
        r.sh("git", "commit", "-q", "-m", "ignore env")
        r.sh("git", "push", "-q", "origin", "main")
        code, out = r.h("doctor")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS api secrets copy", out)
        self.assertNotIn("dev-secret-value", out)


class GenericUnchanged(unittest.TestCase):
    def test_generic_detect_still_works(self):
        r = Repo(files={"go.mod": "module x\n"})
        self.addCleanup(r.close)
        code, out = r.h("detect")
        self.assertEqual(code, 0, out)
        self.assertIn("go test", out)


class LocalhostProveRedacted(unittest.TestCase):
    """Ticket 04: prove/checks hit the run server; auth never lands in verify artifacts."""

    def setUp(self):
        self.r = ApiRepo()
        self.addCleanup(self.r.close)
        (self.r.run_dir / "intent.md").write_text(INTENT_API)
        code, out = self.r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)

    def tearDown(self):
        self.r.h("api", "server", "stop", "ABC-1")

    def test_prove_hits_localhost_and_redacts_auth_in_evidence(self):
        r = self.r
        code, out = r.h("prove", "ABC-1", "A1", "--method", "api", "--cmd", _localhost_cmd())
        self.assertEqual(code, 0, out)
        self.assertIn("PROOF A1 pass", out)
        self.assertNotIn(TOKEN, out)
        rows = [json.loads(l) for l in (r.run_dir / "verify" / "proofs.jsonl").read_text().splitlines()]
        row = rows[-1]
        self.assertEqual(row["result"], "pass")
        evidence = Path(row["evidence"]).read_text()
        self.assertNotIn(TOKEN, evidence)
        self.assertNotIn(TOKEN, row.get("cmd", ""))
        self.assertIn("***", evidence)
        blob = (r.run_dir / "verify" / "proofs.jsonl").read_text()
        self.assertNotIn(TOKEN, blob)

    def prove(self, cmd):
        code, out = self.r.h("prove", "ABC-1", "A1", "--method", "api", "--cmd", cmd)
        path = self.r.run_dir / "verify" / "proofs.jsonl"
        rows = [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []
        return code, out, rows

    def python(self, code):
        return f"{shlex.quote(sys.executable)} -c {shlex.quote(code)}"

    def test_a_proof_records_the_calls_it_made(self):
        port = self.r.h("state", "ABC-1", "--get", "api_port")[1].strip()
        code, out, rows = self.prove(_localhost_cmd())
        self.assertEqual(code, 0, out)
        self.assertEqual(rows[-1]["calls"], [{"method": "GET", "url": f"127.0.0.1:{port}/", "status": 200}])
        self.assertIn(f"CALLS GET 127.0.0.1:{port}/ 200", out)
        self.assertIn(f":{port}/", rows[-1]["cmd"])  # the command as it can be replayed

    def test_a_client_that_ignores_proxies_and_writes_the_port_out_is_seen(self):
        port = self.r.h("state", "ABC-1", "--get", "api_port")[1].strip()
        code, out, rows = self.prove(self.python(
            f"import http.client; c = http.client.HTTPConnection('localhost:{port}'); "
            f"c.request('GET', '/?token={TOKEN}', headers={{'Authorization': 'Bearer {TOKEN}'}}); "
            "assert c.getresponse().status == 200"))
        self.assertEqual(code, 0, out)
        self.assertEqual([c["url"] for c in rows[-1]["calls"]], [f"127.0.0.1:{port}/"])
        self.assertNotIn(TOKEN, json.dumps(rows))

    def test_the_harness_own_probe_is_seen(self):
        code, out, rows = self.prove(f"{shlex.quote(sys.executable)} {shlex.quote(str(HARNESS))} "
                                     "api probe ABC-1 / --save A1")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(rows[-1]["calls"]), 1)

    def test_a_proof_that_calls_nothing_is_refused(self):
        dead = "import socket; s = socket.create_server(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); "
        for cmd in ("true", self.python("print('GET / 200')"), self.python(
                dead + "import contextlib, urllib.request\n"
                "with contextlib.suppress(OSError): urllib.request.urlopen(f'http://127.0.0.1:{p}/')")):
            code, out, rows = self.prove(cmd)
            self.assertEqual(code, 1, out)
            self.assertIn("this one made none", out)
            self.assertEqual(rows, [])

    def test_a_row_that_names_no_call_does_not_verify(self):
        self.assertEqual(self.prove(_localhost_cmd())[0], 0)
        path = self.r.run_dir / "verify" / "proofs.jsonl"
        row = json.loads(path.read_text())
        del row["calls"]
        path.write_text(json.dumps(row) + "\n")
        code, out = self.r.h("verify-index", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("A1: an [api] proof records the calls", out)

    def test_prove_note_is_redacted_in_artifacts_and_transcript(self):
        r = self.r
        note = f"blocked on Bearer {TOKEN}"
        code, out = r.h("prove", "ABC-1", "A1", "--method", "api",
                        "--result", "not-verified", "--note", note)
        self.assertEqual(code, 0, out)
        self.assertNotIn(TOKEN, out)
        self.assertIn("Bearer ***", out)
        row = [json.loads(l) for l in (r.run_dir / "verify" / "proofs.jsonl").read_text().splitlines()][-1]
        self.assertNotIn(TOKEN, row["note"])
        self.assertIn("***", row["note"])

    def test_checks_hit_localhost_and_redact_auth_in_logs(self):
        r = self.r
        code, out = r.h("checks", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS test", out)
        self.assertNotIn(TOKEN, out)
        log = (r.run_dir / "logs" / "check-test.log").read_text()
        self.assertNotIn(TOKEN, log)
        self.assertIn("***", log)
        checks = json.loads((r.run_dir / "verify" / "checks.json").read_text())
        dumped = json.dumps(checks)
        self.assertNotIn(TOKEN, dumped)


BASE_OPENAPI = {
    "openapi": "3.0.0",
    "info": {"title": "demo", "version": "1.0.0"},
    "paths": {
        "/items": {
            "get": {
                "responses": {"200": {"description": "ok"}},
            },
            "post": {
                "responses": {"201": {"description": "created"}},
            },
        },
    },
}

HEAD_COMPATIBLE = {
    "openapi": "3.0.0",
    "info": {"title": "demo", "version": "1.1.0"},
    "paths": {
        "/items": {
            "get": {
                "responses": {"200": {"description": "ok"}},
            },
            "post": {
                "responses": {"201": {"description": "created"}},
            },
        },
        "/health": {
            "get": {
                "responses": {"200": {"description": "ok"}},
            },
        },
    },
}

HEAD_BREAKING = {
    "openapi": "3.0.0",
    "info": {"title": "demo", "version": "2.0.0"},
    "paths": {
        "/items": {
            "get": {
                "responses": {"200": {"description": "ok"}},
            },
            # post removed → breaking
        },
    },
}


class OpenApiDiff(unittest.TestCase):
    """Pure OpenAPI breaking/changelog detection (ticket 05)."""

    def test_compatible_addition_is_changelog_only(self):
        result = api.diff_openapi(BASE_OPENAPI, HEAD_COMPATIBLE)
        self.assertEqual(result["breaking"], [])
        self.assertTrue(any("/health" in line for line in result["changelog"]))

    def test_removed_method_is_breaking(self):
        result = api.diff_openapi(BASE_OPENAPI, HEAD_BREAKING)
        self.assertTrue(any("POST /items" in line for line in result["breaking"]))

    def test_removed_path_is_breaking(self):
        head = {"openapi": "3.0.0", "info": {"title": "demo", "version": "2"}, "paths": {}}
        result = api.diff_openapi(BASE_OPENAPI, head)
        self.assertTrue(any("removed path /items" in line for line in result["breaking"]))

    def test_removed_response_is_breaking(self):
        head = json.loads(json.dumps(BASE_OPENAPI))
        del head["paths"]["/items"]["get"]["responses"]["200"]
        result = api.diff_openapi(BASE_OPENAPI, head)
        self.assertTrue(any("removed response 200 on GET /items" in line for line in result["breaking"]))


def _schema_op(
    *,
    response_props: dict | None = None,
    response_required: list[str] | None = None,
    request_props: dict | None = None,
    request_required: list[str] | None = None,
    parameters: list[dict] | None = None,
    components: dict | None = None,
    response_schema: dict | None = None,
    request_schema: dict | None = None,
) -> dict:
    """Build a minimal OpenAPI doc with one GET+POST /items for schema-depth tests."""
    get_schema = response_schema
    if get_schema is None and response_props is not None:
        get_schema = {
            "type": "object",
            "properties": response_props,
            **({"required": response_required} if response_required else {}),
        }
    post_schema = request_schema
    if post_schema is None and request_props is not None:
        post_schema = {
            "type": "object",
            "properties": request_props,
            **({"required": request_required} if request_required else {}),
        }
    paths: dict = {"/items": {}}
    if get_schema is not None:
        paths["/items"]["get"] = {
            "responses": {
                "200": {
                    "description": "ok",
                    "content": {"application/json": {"schema": get_schema}},
                }
            }
        }
        if parameters is not None:
            paths["/items"]["get"]["parameters"] = parameters
    if post_schema is not None:
        paths["/items"]["post"] = {
            "requestBody": {
                "content": {"application/json": {"schema": post_schema}},
            },
            "responses": {"201": {"description": "created"}},
        }
    doc: dict = {
        "openapi": "3.0.0",
        "info": {"title": "demo", "version": "1.0.0"},
        "paths": paths,
    }
    if components is not None:
        doc["components"] = components
    return doc


class OpenApiSchemaDiff(unittest.TestCase):
    """Gap-closure 03: schema-depth contract diff (fields, types, enums, $ref)."""

    def test_gap_repro_removed_field_and_type_change(self):
        base = _schema_op(response_props={"id": {"type": "string"}, "name": {"type": "string"}})
        head = _schema_op(response_props={"id": {"type": "integer"}})  # name gone; id type changed
        result = api.diff_openapi(base, head)
        self.assertEqual(len(result["breaking"]), 2, result["breaking"])
        self.assertIn("GET /items response.200 name field removed", result["breaking"])
        self.assertIn("GET /items response.200 id type changed", result["breaking"])

    def test_response_field_removed_is_breaking(self):
        base = _schema_op(response_props={"id": {"type": "string"}, "name": {"type": "string"}})
        head = _schema_op(response_props={"id": {"type": "string"}})
        result = api.diff_openapi(base, head)
        self.assertIn("GET /items response.200 name field removed", result["breaking"])

    def test_response_type_changed_is_breaking(self):
        base = _schema_op(response_props={"id": {"type": "string"}})
        head = _schema_op(response_props={"id": {"type": "integer"}})
        result = api.diff_openapi(base, head)
        self.assertIn("GET /items response.200 id type changed", result["breaking"])

    def test_request_type_changed_is_breaking(self):
        base = _schema_op(request_props={"age": {"type": "string"}})
        head = _schema_op(request_props={"age": {"type": "integer"}})
        result = api.diff_openapi(base, head)
        self.assertIn("POST /items request.body age type changed", result["breaking"])

    def test_newly_required_request_field_is_breaking(self):
        base = _schema_op(
            request_props={"email": {"type": "string"}, "name": {"type": "string"}},
            request_required=["name"],
        )
        head = _schema_op(
            request_props={"email": {"type": "string"}, "name": {"type": "string"}},
            request_required=["name", "email"],
        )
        result = api.diff_openapi(base, head)
        self.assertIn("POST /items request.body email newly required", result["breaking"])

    def test_new_required_request_field_is_breaking(self):
        base = _schema_op(request_props={"name": {"type": "string"}}, request_required=["name"])
        head = _schema_op(
            request_props={"name": {"type": "string"}, "email": {"type": "string"}},
            request_required=["name", "email"],
        )
        result = api.diff_openapi(base, head)
        self.assertIn("POST /items request.body email newly required", result["breaking"])

    def test_newly_required_parameter_is_breaking(self):
        base = _schema_op(
            response_props={"ok": {"type": "boolean"}},
            parameters=[{
                "name": "limit", "in": "query", "required": False,
                "schema": {"type": "integer"},
            }],
        )
        head = _schema_op(
            response_props={"ok": {"type": "boolean"}},
            parameters=[{
                "name": "limit", "in": "query", "required": True,
                "schema": {"type": "integer"},
            }],
        )
        result = api.diff_openapi(base, head)
        self.assertIn("GET /items parameter.query limit newly required", result["breaking"])

    def test_new_required_parameter_is_breaking(self):
        base = _schema_op(response_props={"ok": {"type": "boolean"}}, parameters=[])
        head = _schema_op(
            response_props={"ok": {"type": "boolean"}},
            parameters=[{
                "name": "token", "in": "header", "required": True,
                "schema": {"type": "string"},
            }],
        )
        result = api.diff_openapi(base, head)
        self.assertIn("GET /items parameter.header token newly required", result["breaking"])

    def test_enum_value_removed_is_breaking(self):
        base = _schema_op(request_props={"status": {"type": "string", "enum": ["a", "b", "c"]}})
        head = _schema_op(request_props={"status": {"type": "string", "enum": ["a", "b"]}})
        result = api.diff_openapi(base, head)
        self.assertIn("POST /items request.body status enum value removed", result["breaking"])

    def test_added_optional_field_is_changelog_only(self):
        base = _schema_op(response_props={"id": {"type": "string"}})
        head = _schema_op(response_props={"id": {"type": "string"}, "extra": {"type": "string"}})
        result = api.diff_openapi(base, head)
        self.assertEqual(result["breaking"], [])
        self.assertTrue(
            any("extra" in line and "added" in line for line in result["changelog"]),
            result["changelog"],
        )

    def test_added_enum_value_is_changelog_only(self):
        base = _schema_op(request_props={"status": {"type": "string", "enum": ["a", "b"]}})
        head = _schema_op(request_props={"status": {"type": "string", "enum": ["a", "b", "c"]}})
        result = api.diff_openapi(base, head)
        self.assertEqual(result["breaking"], [])
        self.assertTrue(
            any("enum" in line and "added" in line for line in result["changelog"]),
            result["changelog"],
        )

    def test_same_document_ref_is_followed(self):
        components = {
            "schemas": {
                "Item": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "name": {"type": "string"},
                    },
                }
            }
        }
        base = _schema_op(
            response_schema={"$ref": "#/components/schemas/Item"},
            components=components,
        )
        head_components = {
            "schemas": {
                "Item": {
                    "type": "object",
                    "properties": {"id": {"type": "integer"}},
                }
            }
        }
        head = _schema_op(
            response_schema={"$ref": "#/components/schemas/Item"},
            components=head_components,
        )
        result = api.diff_openapi(base, head)
        self.assertIn("GET /items response.200 name field removed", result["breaking"])
        self.assertIn("GET /items response.200 id type changed", result["breaking"])

    def test_cross_file_ref_reported_not_compared(self):
        base = _schema_op(response_schema={"$ref": "./other.json#/components/schemas/Item"})
        head = _schema_op(response_schema={"$ref": "./other.json#/components/schemas/Item"})
        result = api.diff_openapi(base, head)
        self.assertEqual(result["breaking"], [])
        self.assertTrue(
            any("not compared" in line for line in result["changelog"]),
            result["changelog"],
        )
        # Must not silently claim the schema is safe / empty of findings.
        self.assertFalse(any("field removed" in line for line in result["breaking"]))

    def test_response_schema_dropped_removes_fields(self):
        """Keeping status 200 but dropping content/schema must not silently clear fields."""
        base = _schema_op(response_props={"id": {"type": "string"}, "name": {"type": "string"}})
        head = {
            "openapi": "3.0.0",
            "info": {"title": "demo", "version": "2"},
            "paths": {
                "/items": {
                    "get": {"responses": {"200": {"description": "ok"}}},
                }
            },
        }
        result = api.diff_openapi(base, head)
        self.assertIn("GET /items response.200 name field removed", result["breaking"])
        self.assertIn("GET /items response.200 id field removed", result["breaking"])

    def test_allof_ref_is_followed(self):
        components = {
            "schemas": {
                "Item": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "name": {"type": "string"},
                    },
                }
            }
        }
        base = _schema_op(
            response_schema={"allOf": [{"$ref": "#/components/schemas/Item"}]},
            components=components,
        )
        head_components = {
            "schemas": {
                "Item": {
                    "type": "object",
                    "properties": {"id": {"type": "integer"}},
                }
            }
        }
        head = _schema_op(
            response_schema={"allOf": [{"$ref": "#/components/schemas/Item"}]},
            components=head_components,
        )
        result = api.diff_openapi(base, head)
        self.assertIn("GET /items response.200 name field removed", result["breaking"])
        self.assertIn("GET /items response.200 id type changed", result["breaking"])

    def test_oneof_reported_not_compared(self):
        base = _schema_op(response_schema={
            "oneOf": [{"type": "string"}, {"type": "integer"}],
        })
        head = _schema_op(response_schema={
            "oneOf": [{"type": "string"}, {"type": "integer"}],
        })
        result = api.diff_openapi(base, head)
        self.assertEqual(result["breaking"], [])
        self.assertTrue(
            any("not compared" in line for line in result["changelog"]),
            result["changelog"],
        )

    def test_path_level_parameter_newly_required(self):
        base = {
            "openapi": "3.0.0",
            "info": {"title": "demo", "version": "1"},
            "paths": {
                "/items": {
                    "parameters": [{
                        "name": "limit", "in": "query", "required": False,
                        "schema": {"type": "integer"},
                    }],
                    "get": {
                        "responses": {
                            "200": {
                                "description": "ok",
                                "content": {
                                    "application/json": {
                                        "schema": {
                                            "type": "object",
                                            "properties": {"ok": {"type": "boolean"}},
                                        }
                                    }
                                },
                            }
                        }
                    },
                }
            },
        }
        head = json.loads(json.dumps(base))
        head["paths"]["/items"]["parameters"][0]["required"] = True
        result = api.diff_openapi(base, head)
        self.assertIn("GET /items parameter.query limit newly required", result["breaking"])

    def test_response_component_ref_is_followed(self):
        base = {
            "openapi": "3.0.0",
            "info": {"title": "demo", "version": "1"},
            "paths": {
                "/items": {
                    "get": {
                        "responses": {
                            "200": {"$ref": "#/components/responses/ItemOk"},
                        }
                    }
                }
            },
            "components": {
                "responses": {
                    "ItemOk": {
                        "description": "ok",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "id": {"type": "string"},
                                        "name": {"type": "string"},
                                    },
                                }
                            }
                        },
                    }
                }
            },
        }
        head = json.loads(json.dumps(base))
        head["components"]["responses"]["ItemOk"]["content"]["application/json"]["schema"][
            "properties"
        ] = {"id": {"type": "integer"}}
        result = api.diff_openapi(base, head)
        self.assertIn("GET /items response.200 name field removed", result["breaking"])
        self.assertIn("GET /items response.200 id type changed", result["breaking"])


class ContractDiffCli(unittest.TestCase):
    """Ticket 05: fetch head from localhost, diff vs base file, write verify/contract/."""

    def _api_repo_with_openapi(self, head_spec: dict, *, require_auth: bool = True) -> Repo:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        openapi_path = Path(tmp.name) / "head-openapi.json"
        openapi_path.write_text(json.dumps(head_spec))
        auth_flags = " --require-auth" if require_auth else ""
        server = (
            f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_SERVER))} "
            f"--port {{port}} --openapi-file {shlex.quote(str(openapi_path))}{auth_flags}"
        )
        r = Repo(test_cmd=_localhost_cmd())
        self.addCleanup(r.close)
        cfg = r.main / ".harness" / "config.toml"
        api_block = f"""
[adapter]
name = "api"

[api]
server = {json.dumps(server)}
openapi = "/openapi.json"
redact_env = ["API_BEARER_TOKEN"]
"""
        cfg.write_text(cfg.read_text().replace("[repo]", api_block + "\n[repo]"))
        r.env = {**r.env, "API_BEARER_TOKEN": TOKEN}
        self.assertEqual(r.h("init", "ABC-1")[0], 0)
        return r

    def test_compatible_diff_writes_artifacts_and_exits_0(self):
        r = self._api_repo_with_openapi(HEAD_COMPATIBLE)
        base_file = r.main / "base-openapi.json"
        base_file.write_text(json.dumps(BASE_OPENAPI))
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        try:
            code, out = r.h("api", "contract-diff", "ABC-1", "--base", str(base_file))
            self.assertEqual(code, 0, out)
            self.assertIn("CONTRACT ok", out)
            self.assertNotIn(TOKEN, out)
            out_dir = r.run_dir / "verify" / "contract"
            self.assertTrue((out_dir / "base.json").exists())
            self.assertTrue((out_dir / "head.json").exists())
            self.assertEqual((out_dir / "breaking.txt").read_text().strip(), "")
            self.assertIn("/health", (out_dir / "changelog.txt").read_text())
            head = json.loads((out_dir / "head.json").read_text())
            self.assertIn("/health", head["paths"])
            # The files its done gate reads: only that command writes them, and the guard lets it.
            self.assertEqual(r.guard("Bash", {"command": f"python3 {HARNESS} api contract-diff ABC-1 --base {base_file}"})[0], 0)
            for name, code in (("breaking.txt", 2), ("build.txt", 2), ("changelog.txt", 0)):
                self.assertEqual(r.guard("Write", {"file_path": str(out_dir / name)})[0], code, name)
                self.assertEqual(r.guard("Read", {"file_path": str(out_dir / name)})[0], 0, name)
            for name in ("base.json", "head.json", "breaking.txt", "changelog.txt"):
                self.assertNotIn(TOKEN, (out_dir / name).read_text())
        finally:
            r.h("api", "server", "stop", "ABC-1")

    def test_breaking_diff_exits_nonzero(self):
        r = self._api_repo_with_openapi(HEAD_BREAKING)
        base_file = r.main / "base-openapi.json"
        base_file.write_text(json.dumps(BASE_OPENAPI))
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        try:
            code, out = r.h("api", "contract-diff", "ABC-1", "--base", str(base_file))
            self.assertEqual(code, 1, out)
            self.assertIn("CONTRACT breaking", out)
            breaking = (r.run_dir / "verify" / "contract" / "breaking.txt").read_text()
            self.assertIn("POST /items", breaking)
            self.assertNotIn(TOKEN, breaking)
        finally:
            r.h("api", "server", "stop", "ABC-1")

    def test_generated_base_from_git_ref(self):
        r = self._api_repo_with_openapi(HEAD_COMPATIBLE)
        (r.main / "openapi.json").write_text(json.dumps(BASE_OPENAPI))
        r.sh("git", "add", "openapi.json")
        r.sh("git", "commit", "-q", "-m", "base openapi")
        r.sh("git", "push", "-q", "origin", "main")
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        try:
            code, out = r.h(
                "api", "contract-diff", "ABC-1", "--generated", "--base-ref", "origin/main",
            )
            self.assertEqual(code, 0, out)
            self.assertIn("CONTRACT ok", out)
            base = json.loads((r.run_dir / "verify" / "contract" / "base.json").read_text())
            self.assertEqual(base["info"]["version"], "1.0.0")
        finally:
            r.h("api", "server", "stop", "ABC-1")

    def test_requires_base_or_generated(self):
        r = self._api_repo_with_openapi(HEAD_COMPATIBLE, require_auth=False)
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        try:
            code, out = r.h("api", "contract-diff", "ABC-1")
            self.assertEqual(code, 2, out)
            self.assertRegex(out.lower(), r"base|generated")
        finally:
            r.h("api", "server", "stop", "ABC-1")

    def test_rejects_base_and_generated_together(self):
        r = self._api_repo_with_openapi(HEAD_COMPATIBLE, require_auth=False)
        base_file = r.main / "base-openapi.json"
        base_file.write_text(json.dumps(BASE_OPENAPI))
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        try:
            code, out = r.h(
                "api", "contract-diff", "ABC-1", "--base", str(base_file), "--generated",
            )
            self.assertEqual(code, 2, out)
            self.assertIn("not both", out.lower())
        finally:
            r.h("api", "server", "stop", "ABC-1")

    def test_missing_base_file_is_fail_not_traceback(self):
        r = self._api_repo_with_openapi(HEAD_COMPATIBLE)
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        try:
            code, out = r.h("api", "contract-diff", "ABC-1", "--base", "no-such-openapi.json")
            self.assertEqual(code, 1, out)
            self.assertIn("FAIL", out)
            self.assertNotIn("Traceback", out)
        finally:
            r.h("api", "server", "stop", "ABC-1")

    def test_schema_depth_breaking_via_cli(self):
        """Gap-closure 03: field removal + type change surface through contract-diff CLI."""
        base = _schema_op(response_props={"id": {"type": "string"}, "name": {"type": "string"}})
        head = _schema_op(response_props={"id": {"type": "integer"}})
        r = self._api_repo_with_openapi(head)
        base_file = r.main / "base-openapi.json"
        base_file.write_text(json.dumps(base))
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        try:
            code, out = r.h("api", "contract-diff", "ABC-1", "--base", str(base_file))
            self.assertEqual(code, 1, out)
            self.assertIn("CONTRACT breaking", out)
            breaking = (r.run_dir / "verify" / "contract" / "breaking.txt").read_text()
            self.assertIn("GET /items response.200 name field removed", breaking)
            self.assertIn("GET /items response.200 id type changed", breaking)
            self.assertNotIn(TOKEN, breaking)
        finally:
            r.h("api", "server", "stop", "ABC-1")


# Prod lags main: still serves /legacy. Main already dropped it. A branch may also remove POST.
PROD_OPENAPI = {
    "openapi": "3.0.0",
    "info": {"title": "demo", "version": "0.9.0"},
    "paths": {
        "/items": {
            "get": {"responses": {"200": {"description": "ok"}}},
            "post": {"responses": {"201": {"description": "created"}}},
        },
        "/legacy": {
            "get": {"responses": {"200": {"description": "old"}}},
        },
    },
}

HEAD_DRIFT_ONLY = {
    "openapi": "3.0.0",
    "info": {"title": "demo", "version": "1.1.0"},
    "paths": {
        "/items": {
            "get": {"responses": {"200": {"description": "ok"}}},
            "post": {"responses": {"201": {"description": "created"}}},
        },
        "/health": {
            "get": {"responses": {"200": {"description": "ok"}}},
        },
    },
}

HEAD_REAL_BREAK = {
    "openapi": "3.0.0",
    "info": {"title": "demo", "version": "2.0.0"},
    "paths": {
        "/items": {
            "get": {"responses": {"200": {"description": "ok"}}},
            # post removed on this branch
        },
        "/health": {
            "get": {"responses": {"200": {"description": "ok"}}},
        },
    },
}


class AttributeDiffs(unittest.TestCase):
    """Ticket 06: intersect prod-vs-head with generated-vs-head; drift → notes."""

    def test_prod_only_break_becomes_note(self):
        prod = api.diff_openapi(PROD_OPENAPI, HEAD_DRIFT_ONLY)
        generated = api.diff_openapi(BASE_OPENAPI, HEAD_DRIFT_ONLY)
        result = api.attribute_diffs(prod, generated)
        self.assertEqual(result["breaking"], [])
        self.assertTrue(any("/health" in line for line in result["changelog"]))
        self.assertTrue(any("removed path /legacy" in line for line in result["notes"]))
        self.assertFalse(any("legacy" in line for line in result["breaking"]))

    def test_break_in_both_stays_breaking(self):
        prod = api.diff_openapi(PROD_OPENAPI, HEAD_REAL_BREAK)
        generated = api.diff_openapi(BASE_OPENAPI, HEAD_REAL_BREAK)
        result = api.attribute_diffs(prod, generated)
        self.assertTrue(any("POST /items" in line for line in result["breaking"]))
        self.assertTrue(any("removed path /legacy" in line for line in result["notes"]))
        self.assertFalse(any("legacy" in line for line in result["breaking"]))


class ContractDiffAttribution(unittest.TestCase):
    """Ticket 06: --attribute with --base writes notes.txt and exits on attributed breaks only."""

    def _repo(self, head_spec: dict) -> Repo:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        openapi_path = Path(tmp.name) / "head-openapi.json"
        openapi_path.write_text(json.dumps(head_spec))
        server = (
            f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_SERVER))} "
            f"--port {{port}} --openapi-file {shlex.quote(str(openapi_path))} --require-auth"
        )
        r = Repo(test_cmd=_localhost_cmd())
        self.addCleanup(r.close)
        cfg = r.main / ".harness" / "config.toml"
        api_block = f"""
[adapter]
name = "api"

[api]
server = {json.dumps(server)}
openapi = "/openapi.json"
redact_env = ["API_BEARER_TOKEN"]
"""
        cfg.write_text(cfg.read_text().replace("[repo]", api_block + "\n[repo]"))
        r.env = {**r.env, "API_BEARER_TOKEN": TOKEN}
        # Generated base = main's committed OpenAPI (lags prod on /legacy only).
        (r.main / "openapi.json").write_text(json.dumps(BASE_OPENAPI))
        r.sh("git", "add", "openapi.json")
        r.sh("git", "commit", "-q", "-m", "base openapi on main")
        r.sh("git", "push", "-q", "origin", "main")
        self.assertEqual(r.h("init", "ABC-1")[0], 0)
        return r

    def test_attribute_requires_base(self):
        r = self._repo(HEAD_DRIFT_ONLY)
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        try:
            code, out = r.h(
                "api", "contract-diff", "ABC-1", "--attribute", "--generated",
                "--base-ref", "origin/main",
            )
            self.assertEqual(code, 2, out)
            self.assertRegex(out.lower(), r"without --generated|requires --base")
        finally:
            r.h("api", "server", "stop", "ABC-1")

    def test_drift_only_exits_0_and_writes_notes(self):
        r = self._repo(HEAD_DRIFT_ONLY)
        prod_file = r.main / "prod-openapi.json"
        prod_file.write_text(json.dumps(PROD_OPENAPI))
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        try:
            code, out = r.h(
                "api", "contract-diff", "ABC-1",
                "--base", str(prod_file), "--attribute", "--base-ref", "origin/main",
            )
            self.assertEqual(code, 0, out)
            self.assertIn("CONTRACT ok", out)
            out_dir = r.run_dir / "verify" / "contract"
            self.assertEqual((out_dir / "breaking.txt").read_text().strip(), "")
            notes = (out_dir / "notes.txt").read_text()
            self.assertIn("removed path /legacy", notes)
            self.assertIn("/health", (out_dir / "changelog.txt").read_text())
            self.assertNotIn(TOKEN, notes)
        finally:
            r.h("api", "server", "stop", "ABC-1")

    def test_attributed_break_exits_nonzero(self):
        r = self._repo(HEAD_REAL_BREAK)
        prod_file = r.main / "prod-openapi.json"
        prod_file.write_text(json.dumps(PROD_OPENAPI))
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        try:
            code, out = r.h(
                "api", "contract-diff", "ABC-1",
                "--base", str(prod_file), "--attribute", "--base-ref", "origin/main",
            )
            self.assertEqual(code, 1, out)
            self.assertIn("CONTRACT breaking", out)
            breaking = (r.run_dir / "verify" / "contract" / "breaking.txt").read_text()
            notes = (r.run_dir / "verify" / "contract" / "notes.txt").read_text()
            self.assertIn("POST /items", breaking)
            self.assertNotIn("legacy", breaking)
            self.assertIn("removed path /legacy", notes)
        finally:
            r.h("api", "server", "stop", "ABC-1")

    def test_without_attribute_prod_drift_still_fails(self):
        """Ticket 05 behavior preserved: prod-only removals fail without --attribute."""
        r = self._repo(HEAD_DRIFT_ONLY)
        prod_file = r.main / "prod-openapi.json"
        prod_file.write_text(json.dumps(PROD_OPENAPI))
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        try:
            code, out = r.h("api", "contract-diff", "ABC-1", "--base", str(prod_file))
            self.assertEqual(code, 1, out)
            breaking = (r.run_dir / "verify" / "contract" / "breaking.txt").read_text()
            self.assertIn("removed path /legacy", breaking)
            self.assertFalse((r.run_dir / "verify" / "contract" / "notes.txt").exists())
        finally:
            r.h("api", "server", "stop", "ABC-1")


class SessionEndGc(unittest.TestCase):
    """Ticket 07: session-scoped multi-server shutdown + gc of gone roots."""

    def setUp(self):
        self.r = ApiRepo()
        self.addCleanup(self.r.close)
        (self.r.main / "tickets" / "ABC-2.md").write_text(
            "# ABC-2\n## Goal\nx\n## Acceptance\n1. y\n## Open\nnone\n\n" + REPO_REALITY)
        self.assertEqual(self.r.h("init", "ABC-2")[0], 0)

    def ledger(self):
        path = self.r.main / ".harness" / "ports.ledger"
        if not path.exists():
            return []
        return [line.split("\t") for line in path.read_text().splitlines() if line.strip()]

    def _start(self, key: str, session: str):
        env = {**self.r.env, "HARNESS_API_SESSION": session}
        p = subprocess.run(
            [sys.executable, str(HARNESS), "api", "server", "start", key],
            cwd=self.r.main, env=env, capture_output=True, text=True,
        )
        return p.returncode, p.stdout + p.stderr

    def _shutdown(self, session: str):
        env = {**self.r.env, "HARNESS_API_SESSION": session}
        p = subprocess.run(
            [sys.executable, str(HARNESS), "api", "server", "shutdown"],
            cwd=self.r.main, env=env, capture_output=True, text=True,
        )
        return p.returncode, p.stdout + p.stderr

    def test_start_records_session_on_ledger(self):
        code, out = self._start("ABC-1", "sess-a")
        self.assertEqual(code, 0, out)
        rows = self.ledger()
        self.assertEqual(len(rows), 1)
        # port inspector root key pid session
        self.assertGreaterEqual(len(rows[0]), 6, rows[0])
        self.assertEqual(rows[0][5], "sess-a")
        self.r.h("api", "server", "stop", "ABC-1")

    def test_shutdown_stops_only_this_session_servers(self):
        self.assertEqual(self._start("ABC-1", "sess-a")[0], 0)
        self.assertEqual(self._start("ABC-2", "sess-b")[0], 0)
        root_a = Path(self.r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        marker_a = root_a / ".harness-port"
        self.assertTrue(marker_a.is_file(), marker_a)
        code, out = self._shutdown("sess-a")
        self.assertEqual(code, 0, out)
        self.assertIn("SHUTDOWN", out)
        self.assertFalse(marker_a.exists(), "SessionEnd shutdown should clear .harness-port")
        status_a = self.r.h("api", "server", "status", "ABC-1")[1]
        status_b = self.r.h("api", "server", "status", "ABC-2")[1]
        self.assertIn("SERVER down", status_a)
        self.assertIn("SERVER up", status_b)
        # bindings survive for resume
        ports = {row[0] for row in self.ledger()}
        self.assertEqual(len(ports), 2, self.ledger())
        self.r.h("api", "server", "stop", "ABC-2")

    def test_shutdown_stops_all_servers_for_same_session(self):
        self.assertEqual(self._start("ABC-1", "sess-a")[0], 0)
        self.assertEqual(self._start("ABC-2", "sess-a")[0], 0)
        code, out = self._shutdown("sess-a")
        self.assertEqual(code, 0, out)
        self.assertIn("SERVER down", self.r.h("api", "server", "status", "ABC-1")[1])
        self.assertIn("SERVER down", self.r.h("api", "server", "status", "ABC-2")[1])
        self.assertEqual(len(self.ledger()), 2)

    def test_gc_reaps_gone_root_and_stops_orphan(self):
        self.assertEqual(self._start("ABC-1", "sess-a")[0], 0)
        row = self.ledger()[0]
        # port inspector root key pid session
        port, root, key, pid = row[0], row[2], row[3], row[4]
        self.assertTrue(Path(root).is_dir())
        # Simulate a removed worktree while the process is still up.
        import shutil
        shutil.rmtree(root)
        code, out = self.r.h("api", "server", "gc")
        self.assertEqual(code, 0, out)
        self.assertIn("GC", out)
        self.assertEqual(self.ledger(), [])
        # orphaned pid should be dead
        self.assertFalse(api._pid_alive(pid))
        # port free for a later claim
        self.assertFalse(api._port_listening(int(port)))

    def test_session_end_hook_shuts_down_api_session(self):
        hook = Path(__file__).resolve().parents[1] / "hooks" / "api_session_end.py"
        self.assertTrue(hook.is_file(), "SessionEnd hook script missing")
        self.assertEqual(self._start("ABC-1", "sess-hook")[0], 0)
        event = json.dumps({"session_id": "sess-hook", "cwd": str(self.r.main)})
        p = subprocess.run(
            [sys.executable, "-I", str(hook)],
            input=event, cwd=self.r.main, env=self.r.env,
            capture_output=True, text=True,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("SERVER down", self.r.h("api", "server", "status", "ABC-1")[1])

    def test_unowned_server_survives_shutdown_with_warn(self):
        # start without a session id → SessionEnd cannot attribute it
        code, out = self.r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("WARN no owner session", out)
        code, out = self._shutdown("sess-other")
        self.assertEqual(code, 0, out)
        self.assertIn("WARN", out)
        self.assertIn("no owner session", out)
        self.assertIn("SERVER up", self.r.h("api", "server", "status", "ABC-1")[1])
        self.r.h("api", "server", "stop", "ABC-1")


class InspectorPortPairs(unittest.TestCase):
    """Ticket 08: ledger assigns a server+inspector pair; {inspector} expands."""

    def setUp(self):
        self.r = ApiRepo()
        self.addCleanup(self.r.close)

    def ledger(self):
        path = self.r.main / ".harness" / "ports.ledger"
        if not path.exists():
            return []
        return [line.split("\t") for line in path.read_text().splitlines() if line.strip()]

    def _pair(self, row):
        self.assertGreaterEqual(len(row), 6, row)
        port, inspector = row[0], row[1]
        self.assertTrue(port.isdigit() and inspector.isdigit(), row)
        self.assertGreaterEqual(int(port), api.BASE_PORT, row)
        self.assertGreaterEqual(int(inspector), api.BASE_INSPECTOR, row)
        self.assertNotEqual(port, inspector, row)
        return port, inspector

    def test_start_claims_port_and_inspector_pair(self):
        code, out = self.r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        rows = self.ledger()
        self.assertEqual(len(rows), 1, rows)
        port, inspector = self._pair(rows[0])
        code, insp_state = self.r.h("state", "ABC-1", "--get", "api_inspector")
        self.assertEqual(code, 0, insp_state)
        self.assertEqual(insp_state.strip(), inspector)
        self.assertIn(f"inspector={inspector}", out)
        self.assertIn(f"port={port}", out)
        self.r.h("api", "server", "stop", "ABC-1")

    def test_resume_reclaims_same_pair(self):
        self.assertEqual(self.r.h("api", "server", "start", "ABC-1")[0], 0)
        port, inspector = self._pair(self.ledger()[0])
        self.assertEqual(self.r.h("api", "server", "stop", "ABC-1")[0], 0)
        code, out = self.r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn(f"port={port}", out)
        self.assertIn(f"inspector={inspector}", out)
        self.assertEqual(self._pair(self.ledger()[0]), (port, inspector))
        self.r.h("api", "server", "stop", "ABC-1")

    def test_two_runs_claim_different_pairs(self):
        (self.r.main / "tickets" / "ABC-2.md").write_text(
            "# ABC-2\n## Goal\nx\n## Acceptance\n1. y\n## Open\nnone\n\n" + REPO_REALITY)
        self.assertEqual(self.r.h("init", "ABC-2")[0], 0)
        self.assertEqual(self.r.h("api", "server", "start", "ABC-1")[0], 0)
        self.assertEqual(self.r.h("api", "server", "start", "ABC-2")[0], 0)
        pairs = [self._pair(row) for row in self.ledger()]
        self.assertEqual(len(pairs), 2, self.ledger())
        ports = {p for p, _ in pairs}
        inspectors = {i for _, i in pairs}
        self.assertEqual(len(ports), 2, pairs)
        self.assertEqual(len(inspectors), 2, pairs)
        self.assertTrue(ports.isdisjoint(inspectors), pairs)
        self.r.h("api", "server", "stop", "ABC-1")
        self.r.h("api", "server", "stop", "ABC-2")

    def test_inspector_placeholder_expands_in_commands(self):
        (self.r.run_dir / "intent.md").write_text(INTENT_API)
        code, out = self.r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        inspector = self._pair(self.ledger()[0])[1]
        code, out = self.r.h(
            "prove", "ABC-1", "A1", "--method", "api",
            "--cmd", (
                f"{shlex.quote(sys.executable)} -c "
                f"\"import http.client, sys; c = http.client.HTTPConnection('127.0.0.1', {{port}}); "
                f"c.request('GET', '/'); c.getresponse(); "
                f"sys.exit(0 if '{{inspector}}' == '{inspector}' else 1)\""
            ),
        )
        self.assertEqual(code, 0, out)
        self.r.h("api", "server", "stop", "ABC-1")

    def test_harness_port_file_written_and_cleared(self):
        root = Path(self.r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        marker = root / ".harness-port"
        self.assertFalse(marker.exists())
        self.assertEqual(self.r.h("api", "server", "start", "ABC-1")[0], 0)
        port, inspector = self._pair(self.ledger()[0])
        pid = self.ledger()[0][4]
        self.assertTrue(marker.is_file(), marker)
        self.assertEqual(marker.read_text().strip(), f"{port} {inspector} {pid}")
        self.assertEqual(self.r.h("api", "server", "stop", "ABC-1")[0], 0)
        self.assertFalse(marker.exists(), "stop should remove .harness-port")
        # Binding survives stop; resume rewrites the marker.
        self.assertEqual(len(self.ledger()), 1)
        self.assertEqual(self.r.h("api", "server", "start", "ABC-1")[0], 0)
        self.assertTrue(marker.is_file())
        self.r.h("api", "server", "stop", "ABC-1")
        self.assertFalse(marker.exists())

    def test_legacy_ledger_row_gains_inspector_on_claim(self):
        # Pre-seed a 5-column legacy row (port root key pid session) with no inspector.
        # Use a port that is free now — never hardcode 8800/9300 (another local app may own them).
        path = self.r.main / ".harness" / "ports.ledger"
        path.parent.mkdir(parents=True, exist_ok=True)
        root = Path(self.r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        free_port = api._next_free_port(api.BASE_PORT, set())
        path.write_text(f"{free_port}\t{root}\tABC-1\t\tsess-legacy\n")
        code, out = self.r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        port, inspector = self._pair(self.ledger()[0])
        self.assertEqual(port, str(free_port))
        self.assertGreaterEqual(int(inspector), api.BASE_INSPECTOR)
        self.assertEqual(self.ledger()[0][3], "ABC-1")
        self.assertIn("sess-legacy", self.ledger()[0][5])
        self.r.h("api", "server", "stop", "ABC-1")


class LocalDbMigrations(unittest.TestCase):
    """Ticket 09: optional [api] migrate runs before boot; local only."""

    def _repo_with_migrate(self, migrate_body: str) -> Repo:
        """ApiRepo whose [api] migrate writes/runs migrate_body (python -c)."""
        r = ApiRepo()
        self.addCleanup(r.close)
        cfg = r.main / ".harness" / "config.toml"
        migrate_cmd = (
            f"{shlex.quote(sys.executable)} -c {shlex.quote(migrate_body)}"
        )
        text = cfg.read_text()
        if "migrate =" in text:
            raise AssertionError("migrate already set")
        cfg.write_text(text.replace(
            "[api]\n",
            f"[api]\nmigrate = {json.dumps(migrate_cmd)}\n",
            1,
        ))
        return r

    def test_server_start_runs_migrate_before_boot(self):
        marker = "migrate-ran.flag"
        body = (
            "from pathlib import Path;"
            f"Path({marker!r}).write_text('ok');"
            "print('migrated')"
        )
        r = self._repo_with_migrate(body)
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        self.assertFalse((root / marker).exists())
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("MIGRATED", out)
        self.assertTrue((root / marker).is_file(), "migrate must run in the worktree")
        self.assertIn("SERVER up", out)
        migrate_log = (r.run_dir / "logs" / "api-migrate.log").read_text()
        self.assertIn("migrated", migrate_log)
        r.h("api", "server", "stop", "ABC-1")

    def test_empty_migrate_is_noop(self):
        r = ApiRepo()
        self.addCleanup(r.close)
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertNotIn("MIGRATED", out)
        self.assertFalse((r.run_dir / "logs" / "api-migrate.log").exists())
        r.h("api", "server", "stop", "ABC-1")

    def test_already_running_skips_migrate(self):
        marker = "migrate-count.txt"
        body = (
            "from pathlib import Path;"
            f"p=Path({marker!r});"
            "p.write_text(str(int(p.read_text())+1) if p.exists() else '1')"
        )
        r = self._repo_with_migrate(body)
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        self.assertEqual(r.h("api", "server", "start", "ABC-1")[0], 0)
        self.assertEqual((root / marker).read_text(), "1")
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("already running", out)
        self.assertNotIn("MIGRATED", out)
        self.assertEqual((root / marker).read_text(), "1", "second start must not re-migrate")
        r.h("api", "server", "stop", "ABC-1")

    def test_migrate_failure_aborts_start(self):
        body = "import sys; print('boom', file=sys.stderr); sys.exit(7)"
        r = self._repo_with_migrate(body)
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertNotEqual(code, 0, out)
        self.assertIn("migrate", out.lower())
        status = r.h("api", "server", "status", "ABC-1")[1]
        self.assertIn("SERVER down", status)
        self.assertFalse(
            (Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip()) / ".harness-port").exists()
        )

    def test_standalone_migrate_command(self):
        marker = "standalone-migrate.flag"
        body = f"from pathlib import Path; Path({marker!r}).write_text('solo')"
        r = self._repo_with_migrate(body)
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        code, out = r.h("api", "migrate", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("MIGRATED", out)
        self.assertTrue((root / marker).is_file())
        self.assertIn("SERVER down", r.h("api", "server", "status", "ABC-1")[1])

    def test_migrate_expands_port_and_inspector_placeholders(self):
        body = (
            "import pathlib,sys;"
            "pathlib.Path('ports.txt').write_text(sys.argv[1]+' '+sys.argv[2])"
        )
        r = ApiRepo()
        self.addCleanup(r.close)
        cfg = r.main / ".harness" / "config.toml"
        migrate_cmd = (
            f"{shlex.quote(sys.executable)} -c {shlex.quote(body)} "
            f"{{port}} {{inspector}}"
        )
        cfg.write_text(cfg.read_text().replace(
            "[api]\n",
            f"[api]\nmigrate = {json.dumps(migrate_cmd)}\n",
            1,
        ))
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        code, out = r.h("api", "migrate", "ABC-1")
        self.assertEqual(code, 0, out)
        row = (r.main / ".harness" / "ports.ledger").read_text().split("\t")
        port, inspector = row[0], row[1]
        self.assertEqual((root / "ports.txt").read_text(), f"{port} {inspector}")

    def test_migrate_log_redacts_auth(self):
        # Print only the secret value; redact() must scrub it from the durable log.
        body = "import os; print('token=' + os.environ['API_BEARER_TOKEN'])"
        r = self._repo_with_migrate(body)
        code, out = r.h("api", "migrate", "ABC-1")
        self.assertEqual(code, 0, out)
        log = (r.run_dir / "logs" / "api-migrate.log").read_text()
        self.assertNotIn(TOKEN, log)
        self.assertIn("token=***", log)

    def test_migrate_runs_before_server_listens(self):
        # Migrate must see the claimed port not listening yet (ordering vs boot).
        body = (
            "import pathlib,socket,sys;"
            "port=int(sys.argv[1]);"
            "s=socket.socket();"
            "listening=(s.connect_ex(('127.0.0.1',port))==0);"
            "s.close();"
            "pathlib.Path('before-boot.txt').write_text('up' if listening else 'down')"
        )
        r = ApiRepo()
        self.addCleanup(r.close)
        cfg = r.main / ".harness" / "config.toml"
        migrate_cmd = (
            f"{shlex.quote(sys.executable)} -c {shlex.quote(body)} {{port}}"
        )
        cfg.write_text(cfg.read_text().replace(
            "[api]\n",
            f"[api]\nmigrate = {json.dumps(migrate_cmd)}\n",
            1,
        ))
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertEqual((root / "before-boot.txt").read_text(), "down")
        self.assertIn("SERVER up", out)
        r.h("api", "server", "stop", "ABC-1")


class SecretsCmpWarn(unittest.TestCase):
    """Ticket 10: warn when worktree secrets drift from main; never auto-resync."""

    def _repo_with_secret(self, main_body: str, worktree_body: str | None = None) -> Repo:
        r = Repo()
        self.addCleanup(r.close)
        (r.main / ".env").write_text(main_body)
        code, out = r.h("bootstrap", "--policy", "solo", "--adapter", "api", "--set", (
            f"api.server={shlex.quote(sys.executable)} {shlex.quote(str(FAKE_SERVER))} --port {{port}}"
        ))
        self.assertEqual(code, 0, out)
        code, out = r.h("init", "ABC-1")
        self.assertEqual(code, 0, out)
        if worktree_body is not None:
            (r.root / ".env").write_text(worktree_body)
        return r

    def test_matching_secrets_are_silent(self):
        r = self._repo_with_secret("TOKEN=same\n", "TOKEN=same\n")
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertNotIn("WARN secrets", out)
        self.assertIn("SERVER up", out)
        r.h("api", "server", "stop", "ABC-1")

    def test_drift_warns_without_failing_or_resyncing(self):
        secret = "TOKEN=main-only-secret-value\n"
        r = self._repo_with_secret(secret, "TOKEN=stale-worktree\n")
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("WARN secrets differ from main: .env (not auto-synced)", out)
        self.assertNotIn("main-only-secret-value", out)
        self.assertNotIn("stale-worktree", out)
        self.assertEqual((r.root / ".env").read_text(), "TOKEN=stale-worktree\n")
        self.assertEqual((r.main / ".env").read_text(), secret)
        self.assertIn("SERVER up", out)
        r.h("api", "server", "stop", "ABC-1")

    def test_missing_worktree_secret_warns(self):
        r = self._repo_with_secret("TOKEN=main\n")
        (r.root / ".env").unlink()
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("WARN secrets differ from main: .env (not auto-synced)", out)
        self.assertFalse((r.root / ".env").exists(), "must not auto-copy on drift")
        r.h("api", "server", "stop", "ABC-1")

    def test_missing_main_secret_warns(self):
        r = self._repo_with_secret("TOKEN=main\n", "TOKEN=worktree-only\n")
        (r.main / ".env").unlink()
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("WARN secrets differ from main: .env (not auto-synced)", out)
        self.assertEqual((r.root / ".env").read_text(), "TOKEN=worktree-only\n")
        self.assertFalse((r.main / ".env").exists(), "must not copy worktree back to main")
        r.h("api", "server", "stop", "ABC-1")

    def test_no_secrets_is_noop(self):
        r = ApiRepo()
        self.addCleanup(r.close)
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertNotIn("WARN secrets", out)
        r.h("api", "server", "stop", "ABC-1")

    def test_already_running_skips_secrets_cmp(self):
        r = self._repo_with_secret("TOKEN=main\n", "TOKEN=main\n")
        self.assertEqual(r.h("api", "server", "start", "ABC-1")[0], 0)
        (r.root / ".env").write_text("TOKEN=drift-while-up\n")
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("already running", out)
        self.assertNotIn("WARN secrets", out)
        r.h("api", "server", "stop", "ABC-1")

    def test_warn_runs_before_migrate(self):
        r = self._repo_with_secret("TOKEN=main\n", "TOKEN=stale\n")
        cfg = r.main / ".harness" / "config.toml"
        body = (
            "from pathlib import Path;"
            "Path('after-warn.txt').write_text('migrated')"
        )
        migrate_cmd = f"{shlex.quote(sys.executable)} -c {shlex.quote(body)}"
        cfg.write_text(cfg.read_text().replace(
            "[api]\n",
            f"[api]\nmigrate = {json.dumps(migrate_cmd)}\n",
            1,
        ))
        root = r.root
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        warn_at = out.find("WARN secrets differ from main: .env (not auto-synced)")
        migrated_at = out.find("MIGRATED")
        self.assertNotEqual(warn_at, -1, out)
        self.assertNotEqual(migrated_at, -1, out)
        self.assertLess(warn_at, migrated_at, out)
        self.assertTrue((root / "after-warn.txt").is_file())
        r.h("api", "server", "stop", "ABC-1")


class HealthWait(unittest.TestCase):
    """After boot, wait for `[api] health`, else the OpenAPI path; abort or reuse accordingly."""

    def _repo(self, server_flags: str = "", *, openapi: str | None = None, health: str | None = None) -> Repo:
        r = Repo()
        self.addCleanup(r.close)
        server = (
            f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_SERVER))} "
            f"--port {{port}}{server_flags}"
        )
        sets = [f"api.server={server}"]
        if openapi is not None:
            sets.append(f"api.openapi={openapi}")
        if health is not None:
            sets.append(f"api.health={health}")
        code, out = r.h(
            "bootstrap", "--policy", "solo", "--adapter", "api", "--set", *sets,
        )
        self.assertEqual(code, 0, out)
        cfg = r.main / ".harness" / "config.toml"
        text = cfg.read_text()
        if "redact_env" not in text:
            cfg.write_text(text.replace(
                "[api]\n",
                '[api]\nredact_env = ["API_BEARER_TOKEN"]\n',
                1,
            ))
        r.env = {**r.env, "API_BEARER_TOKEN": TOKEN}
        code, out = r.h("init", "ABC-1")
        self.assertEqual(code, 0, out)
        return r

    def test_waits_for_openapi_then_writes_harness_port(self):
        import time
        import urllib.request

        r = self._repo(" --ready-after 0.4")
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        t0 = time.monotonic()
        code, out = r.h("api", "server", "start", "ABC-1")
        elapsed = time.monotonic() - t0
        self.assertEqual(code, 0, out)
        self.assertIn("SERVER up", out)
        self.assertGreaterEqual(elapsed, 0.35, f"start returned too fast ({elapsed:.3f}s); must wait for OpenAPI")
        marker = root / ".harness-port"
        self.assertTrue(marker.is_file(), "`.harness-port` only after healthy OpenAPI")
        port = int(marker.read_text().split()[0])
        req = urllib.request.Request(f"http://127.0.0.1:{port}/openapi.json")
        with urllib.request.urlopen(req, timeout=2) as resp:
            self.assertEqual(resp.status, 200)
        r.h("api", "server", "stop", "ABC-1")

    def test_health_failure_aborts_without_server_or_marker(self):
        r = self._repo(" --openapi-fail")
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertNotEqual(code, 0, out)
        self.assertTrue(
            "openapi" in out.lower() or "health" in out.lower(),
            out,
        )
        self.assertIn("SERVER down", r.h("api", "server", "status", "ABC-1")[1])
        self.assertFalse((root / ".harness-port").exists())

    def test_health_sends_bearer_from_redact_env(self):
        # require-auth OpenAPI: health must send Bearer or start fails.
        r = self._repo(" --require-auth")
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("SERVER up", out)
        r.h("api", "server", "stop", "ABC-1")

    def test_custom_openapi_path(self):
        r = self._repo(" --openapi-path /v1/spec.json", openapi="/v1/spec.json")
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("SERVER up", out)
        r.h("api", "server", "stop", "ABC-1")

    def test_health_path_is_enough_without_openapi(self):
        r = self._repo(" --missing /openapi.json --require-auth", health="/health")
        self.addCleanup(r.h, "api", "server", "stop", "ABC-1")
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("SERVER up", out)
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("already running", out)

    def test_health_wins_over_openapi_for_readiness(self):
        r = self._repo(" --openapi-path /v1/spec.json --openapi-fail", openapi="/v1/spec.json", health="/health")
        self.addCleanup(r.h, "api", "server", "stop", "ABC-1")
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)

    def test_a_running_server_is_asked_on_the_health_path(self):
        r = self._repo(" --missing /health")
        self.addCleanup(r.h, "api", "server", "stop", "ABC-1")
        self.assertEqual(r.h("api", "server", "start", "ABC-1")[0], 0)
        cfg = r.main / ".harness" / "config.toml"
        cfg.write_text(cfg.read_text().replace("[api]\n", '[api]\nhealth = "/health"\n', 1))
        code, out = r.h("api", "server", "start", "ABC-1")  # it still answers on /openapi.json
        self.assertNotEqual(code, 0, out)
        self.assertNotIn("already running", out)

    def test_a_failed_start_names_the_address_and_the_setting(self):
        for flags, health, path in ((" --missing /openapi.json", None, "/openapi.json"),
                                    (" --missing /health", "health", "/health")):
            with self.subTest(path=path):
                r = self._repo(flags, health=health)
                self.addCleanup(r.h, "api", "server", "stop", "ABC-1")
                code, out = r.h("api", "server", "start", "ABC-1")
                self.assertNotEqual(code, 0, out)
                self.assertRegex(out, rf"http://127\.0\.0\.1:\d+{path} ")
                self.assertIn("[api] health", out)
                self.assertIn(".harness-dev.log", out)

    def test_a_health_that_is_no_path_fails_the_start_and_leaves_no_server(self):
        for value, asked in (("true", "/True"), ("1", "/1"), ('"/a b"', "/a b")):
            with self.subTest(health=value):
                r = self._repo(f" --missing {shlex.quote(asked)}")
                self.addCleanup(r.h, "api", "server", "stop", "ABC-1")
                cfg = r.main / ".harness" / "config.toml"
                cfg.write_text(cfg.read_text().replace("[api]\n", f"[api]\nhealth = {value}\n", 1))
                code, out = r.h("api", "server", "start", "ABC-1")
                self.assertNotEqual(code, 0, out)
                self.assertIn("[api] health", out)
                self.assertNotIn("Traceback", out)
                port = int(r.h("state", "ABC-1", "--get", "api_port")[1])
                with self.assertRaises(ConnectionRefusedError):
                    socket.create_connection(("127.0.0.1", port), timeout=2).close()

    def test_a_blank_health_is_no_health(self):
        self.assertEqual(api.ready_path({"api": {"health": " "}}), "/openapi.json")
        self.assertEqual(api.ready_path({"api": {"health": "health?deep=1"}}), "/health?deep=1")

    def test_already_running_reuses_when_healthy(self):
        r = self._repo()
        self.assertEqual(r.h("api", "server", "start", "ABC-1")[0], 0)
        pid1 = r.h("state", "ABC-1", "--get", "api_pid")[1].strip()
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("already running", out)
        pid2 = r.h("state", "ABC-1", "--get", "api_pid")[1].strip()
        self.assertEqual(pid1, pid2)
        r.h("api", "server", "stop", "ABC-1")

    def test_already_running_unhealthy_restarts(self):
        # Alive pid that does not serve HTTP → health fails → full restart.
        import os
        import signal
        import time

        r = self._repo()
        self.assertEqual(r.h("api", "server", "start", "ABC-1")[0], 0)
        pid1 = r.h("state", "ABC-1", "--get", "api_pid")[1].strip()
        os.kill(int(pid1), signal.SIGKILL)
        for _ in range(50):
            try:
                os.kill(int(pid1), 0)
                time.sleep(0.05)
            except ProcessLookupError:
                break
        sleeper = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            start_new_session=True,
        )
        self.addCleanup(lambda: sleeper.send_signal(signal.SIGKILL))
        r.h("state", "ABC-1", "--set", f"api_pid={sleeper.pid}")
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertNotIn("already running", out)
        pid2 = r.h("state", "ABC-1", "--get", "api_pid")[1].strip()
        self.assertNotEqual(str(sleeper.pid), pid2)
        self.assertIn("SERVER up", out)
        r.h("api", "server", "stop", "ABC-1")

    def test_kill_pid_permission_error_counts_as_stopped(self):
        # macOS: killpg on a dead-but-unreaped group raises PermissionError, not
        # ProcessLookupError. stop_server must treat that as already stopped (gap D3).
        import signal
        from unittest import mock

        r = self._repo()
        self.assertEqual(r.h("api", "server", "start", "ABC-1")[0], 0)
        run = core.Run("ABC-1", start=r.main).require()
        # Replace the healthy server with a live pid that looks unreaped to killpg.
        old = run.state().api_pid
        if old:
            try:
                import os
                os.kill(int(old), signal.SIGKILL)
            except ProcessLookupError:
                pass
        sleeper = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            start_new_session=True,
        )
        self.addCleanup(lambda: sleeper.send_signal(signal.SIGKILL))
        run.set(api_pid=str(sleeper.pid))

        def kill_zombie_like(_pid, sig):
            # kill(pid, 0) still sees the unreaped pid; signalling it gets EPERM.
            if sig == 0:
                return None
            raise PermissionError("EPERM")

        with mock.patch("os.killpg", side_effect=PermissionError("EPERM")):
            with mock.patch("os.kill", side_effect=kill_zombie_like):
                lines = api.stop_server(run)
        self.assertTrue(any("STOPPED" in ln for ln in lines), lines)
        self.assertEqual(run.state().api_pid, "")


class HarnessDevLog(unittest.TestCase):
    """Ticket 12: server stdout/stderr lives at worktree `.harness-dev.log`."""

    def _repo(self, server_flags: str = "") -> Repo:
        r = Repo()
        self.addCleanup(r.close)
        server = (
            f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_SERVER))} "
            f"--port {{port}}{server_flags}"
        )
        code, out = r.h(
            "bootstrap", "--policy", "solo", "--adapter", "api",
            "--set", f"api.server={server}",
        )
        self.assertEqual(code, 0, out)
        code, out = r.h("init", "ABC-1")
        self.assertEqual(code, 0, out)
        return r

    def test_server_start_logs_to_worktree_harness_dev_log(self):
        r = self._repo()
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        log = root / ".harness-dev.log"
        self.assertTrue(log.is_file(), "boot must log to <ROOT>/.harness-dev.log")
        body = log.read_text()
        cmd_line = next((ln for ln in body.splitlines() if ln.startswith("$ ")), "")
        self.assertIn("fake_api_server", cmd_line, body)
        self.assertIn("ready port=", body, body)
        legacy = r.main / "task" / "ABC-1" / "logs" / "api-server.log"
        self.assertFalse(legacy.exists(), "api-server.log under task/ must not be written")
        r.h("api", "server", "stop", "ABC-1")

    def test_health_failure_cites_harness_dev_log(self):
        r = self._repo(" --openapi-fail")
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertNotEqual(code, 0, out)
        self.assertIn(str(root / ".harness-dev.log"), out)
        self.assertNotIn("api-server.log", out)
        self.assertTrue((root / ".harness-dev.log").is_file())

    def test_bind_failure_cites_harness_dev_log(self):
        r = Repo()
        self.addCleanup(r.close)
        boom = (
            f"{shlex.quote(sys.executable)} -c "
            f"{shlex.quote('raise SystemExit(1)')} {{port}}"
        )
        code, out = r.h(
            "bootstrap", "--policy", "solo", "--adapter", "api",
            "--set", f"api.server={boom}",
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(r.h("init", "ABC-1")[0], 0)
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertNotEqual(code, 0, out)
        self.assertIn("did not come up", out)
        self.assertIn(str(root / ".harness-dev.log"), out)
        self.assertNotIn("api-server.log", out)
        self.assertTrue((root / ".harness-dev.log").is_file())

    def test_boot_appends_cmd_and_ready_lines(self):
        """Within one boot, the log appends the `$ cmd` line plus server stdout."""
        r = self._repo()
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        self.assertEqual(r.h("api", "server", "start", "ABC-1")[0], 0)
        body = (root / ".harness-dev.log").read_text()
        self.assertEqual(body.count("$ "), 1, body)
        self.assertIn("ready port=", body)
        r.h("api", "server", "stop", "ABC-1")

    def test_bootstrap_excludes_harness_dev_log(self):
        r = Repo()
        self.addCleanup(r.close)
        code, out = r.h("bootstrap", "--policy", "solo", "--adapter", "api")
        self.assertEqual(code, 0, out)
        exclude = (r.main / ".git" / "info" / "exclude").read_text().splitlines()
        self.assertIn(".harness-dev.log", exclude)


class ClearHarnessDevLogOnStop(unittest.TestCase):
    """Ticket 16: stop / SessionEnd shutdown / cleanup remove `.harness-dev.log`."""

    def _repo(self) -> Repo:
        r = Repo()
        self.addCleanup(r.close)
        server = (
            f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_SERVER))} "
            f"--port {{port}}"
        )
        code, out = r.h(
            "bootstrap", "--policy", "solo", "--adapter", "api",
            "--set", f"api.server={server}",
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(r.h("init", "ABC-1")[0], 0)
        return r

    def test_server_stop_removes_harness_dev_log(self):
        r = self._repo()
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        self.assertEqual(r.h("api", "server", "start", "ABC-1")[0], 0)
        log = root / ".harness-dev.log"
        self.assertTrue(log.is_file())
        code, out = r.h("api", "server", "stop", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertFalse(log.exists(), "stop must remove .harness-dev.log")

    def test_stop_missing_log_is_silent(self):
        r = self._repo()
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        self.assertEqual(r.h("api", "server", "start", "ABC-1")[0], 0)
        (root / ".harness-dev.log").unlink()
        code, out = r.h("api", "server", "stop", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertFalse((root / ".harness-dev.log").exists())

    def test_fresh_start_after_stop_has_one_boot_line(self):
        r = self._repo()
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        self.assertEqual(r.h("api", "server", "start", "ABC-1")[0], 0)
        self.assertEqual(r.h("api", "server", "stop", "ABC-1")[0], 0)
        self.assertFalse((root / ".harness-dev.log").exists())
        self.assertEqual(r.h("api", "server", "start", "ABC-1")[0], 0)
        body = (root / ".harness-dev.log").read_text()
        self.assertEqual(body.count("$ "), 1, body)
        r.h("api", "server", "stop", "ABC-1")

    def test_shutdown_removes_log_for_stopped_roots(self):
        r = ApiRepo()
        self.addCleanup(r.close)
        (r.main / "tickets" / "ABC-2.md").write_text(
            "# ABC-2\n## Goal\nx\n## Acceptance\n1. y\n## Open\nnone\n\n" + REPO_REALITY)
        self.assertEqual(r.h("init", "ABC-2")[0], 0)
        root1 = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        root2 = Path(r.h("state", "ABC-2", "--get", "worktree")[1].strip())

        def start(key, session):
            env = {**r.env, "HARNESS_API_SESSION": session}
            p = subprocess.run(
                [sys.executable, str(HARNESS), "api", "server", "start", key],
                cwd=r.main, env=env, capture_output=True, text=True,
            )
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

        start("ABC-1", "sess-a")
        start("ABC-2", "sess-b")
        self.assertTrue((root1 / ".harness-dev.log").is_file())
        self.assertTrue((root2 / ".harness-dev.log").is_file())
        env = {**r.env, "HARNESS_API_SESSION": "sess-a"}
        p = subprocess.run(
            [sys.executable, str(HARNESS), "api", "server", "shutdown"],
            cwd=r.main, env=env, capture_output=True, text=True,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertFalse((root1 / ".harness-dev.log").exists())
        self.assertTrue((root2 / ".harness-dev.log").is_file())
        r.h("api", "server", "stop", "ABC-2")

    def test_cleanup_removes_harness_dev_log(self):
        r = self._repo()
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        self.assertEqual(r.h("api", "server", "start", "ABC-1")[0], 0)
        self.assertTrue((root / ".harness-dev.log").is_file())
        run = core.Run("ABC-1", start=r.main).require()
        lines = api.cleanup(run)
        self.assertTrue(any("STOPPED" in ln or "RELEASED" in ln for ln in lines), lines)
        self.assertFalse(
            (root / ".harness-dev.log").exists(),
            f"cleanup must remove log; lines={lines!r}",
        )


class E2eDbSeed(unittest.TestCase):
    """Ticket 13: optional [api] seed for idempotent local fixture seed (e2e path)."""

    def _repo_with_seed(self, seed_body: str) -> Repo:
        r = ApiRepo()
        self.addCleanup(r.close)
        cfg = r.main / ".harness" / "config.toml"
        seed_cmd = f"{shlex.quote(sys.executable)} -c {shlex.quote(seed_body)}"
        text = cfg.read_text()
        if "seed =" in text:
            raise AssertionError("seed already set")
        cfg.write_text(text.replace(
            "[api]\n",
            f"[api]\nseed = {json.dumps(seed_cmd)}\n",
            1,
        ))
        return r

    def test_standalone_seed_runs_in_worktree(self):
        marker = "standalone-seed.flag"
        body = f"from pathlib import Path; Path({marker!r}).write_text('seeded'); print('seeded')"
        r = self._repo_with_seed(body)
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        code, out = r.h("api", "seed", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("SEEDED", out)
        self.assertTrue((root / marker).is_file())
        seed_log = (r.run_dir / "logs" / "api-seed.log").read_text()
        self.assertIn("seeded", seed_log)

    def test_empty_seed_is_noop(self):
        r = ApiRepo()
        self.addCleanup(r.close)
        code, out = r.h("api", "seed", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("skipped", out.lower())
        self.assertFalse((r.run_dir / "logs" / "api-seed.log").exists())

    def test_seed_failure_exits_nonzero(self):
        body = (
            "import os,sys;"
            "print('boom token=' + os.environ['API_BEARER_TOKEN'], file=sys.stderr);"
            "sys.exit(9)"
        )
        r = self._repo_with_seed(body)
        code, out = r.h("api", "seed", "ABC-1")
        self.assertNotEqual(code, 0, out)
        self.assertIn("api-seed.log", out)
        log = (r.run_dir / "logs" / "api-seed.log").read_text()
        self.assertIn("boom", log)
        self.assertNotIn(TOKEN, log)

    def test_seed_expands_port_and_inspector_placeholders(self):
        body = (
            "import pathlib,sys;"
            "pathlib.Path('seed-ports.txt').write_text(sys.argv[1]+' '+sys.argv[2])"
        )
        r = ApiRepo()
        self.addCleanup(r.close)
        cfg = r.main / ".harness" / "config.toml"
        seed_cmd = (
            f"{shlex.quote(sys.executable)} -c {shlex.quote(body)} "
            f"{{port}} {{inspector}}"
        )
        cfg.write_text(cfg.read_text().replace(
            "[api]\n",
            f"[api]\nseed = {json.dumps(seed_cmd)}\n",
            1,
        ))
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        code, out = r.h("api", "seed", "ABC-1")
        self.assertEqual(code, 0, out)
        row = (r.main / ".harness" / "ports.ledger").read_text().split("\t")
        port, inspector = row[0], row[1]
        self.assertEqual((root / "seed-ports.txt").read_text(), f"{port} {inspector}")

    def test_seed_log_redacts_auth(self):
        body = "import os; print('token=' + os.environ['API_BEARER_TOKEN'])"
        r = self._repo_with_seed(body)
        code, out = r.h("api", "seed", "ABC-1")
        self.assertEqual(code, 0, out)
        log = (r.run_dir / "logs" / "api-seed.log").read_text()
        self.assertNotIn(TOKEN, log)
        self.assertIn("token=***", log)

    def test_server_start_does_not_run_seed(self):
        marker = "seed-on-start.flag"
        body = f"from pathlib import Path; Path({marker!r}).write_text('nope')"
        r = self._repo_with_seed(body)
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertNotIn("SEEDED", out)
        self.assertFalse((root / marker).exists())
        self.assertFalse((r.run_dir / "logs" / "api-seed.log").exists())
        r.h("api", "server", "stop", "ABC-1")


SAMPLE_COVERAGE_MAP = """\
areas:
  - tags: [smoke]
    match: [src/index.ts, src/app.ts]
  - tags: [app-config, lend]
    match: [src/lib/requireFeature*, src/lib/featureAccess/**]
  - tags: [scan]
    upstream: true
    match: [src/clients/ScanClient*]
"""


class CoverageMap(unittest.TestCase):
    """Ticket 14: coverage-map tag select + generate unmapped (deep-dive §8.3)."""

    def _repo_with_map(self, map_text: str = SAMPLE_COVERAGE_MAP, *, cfg_path: str | None = None) -> Repo:
        r = ApiRepo()
        self.addCleanup(r.close)
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        rel = cfg_path or "e2e/coverage-map.yaml"
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(map_text)
        if cfg_path is not None:
            cfg = r.main / ".harness" / "config.toml"
            cfg.write_text(cfg.read_text().replace(
                "[api]\n",
                f"[api]\ncoverage_map = {json.dumps(cfg_path)}\n",
                1,
            ))
        return r

    def test_selects_tags_for_matching_paths_and_always_smoke(self):
        r = self._repo_with_map()
        code, out = r.h(
            "api", "coverage-map", "ABC-1",
            "--path", "src/lib/requireFeature.ts",
            "--path", "README.md",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("TAGS", out)
        # smoke always; app-config/lend from the match; README is not an unmapped candidate
        tags_line = next(line for line in out.splitlines() if line.startswith("TAGS"))
        tags = tags_line.split()[1:]
        self.assertIn("smoke", tags)
        self.assertIn("app-config", tags)
        self.assertIn("lend", tags)
        self.assertNotIn("scan", tags)

    def test_lists_unmapped_src_and_migration_paths(self):
        r = self._repo_with_map()
        code, out = r.h(
            "api", "coverage-map", "ABC-1",
            "--path", "src/newthing/foo.ts",
            "--path", "db/migrations/002_add.sql",
            "--path", "README.md",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("src/newthing/foo.ts", out)
        self.assertIn("db/migrations/002_add.sql", out)
        self.assertNotIn("README.md", out.split("UNMAPPED", 1)[-1] if "UNMAPPED" in out else out)

    def test_generate_appends_unmapped_to_nearest_area(self):
        r = self._repo_with_map()
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        # Near app-config (src/lib/…) but not covered by existing globs.
        unmapped = "src/lib/gates/newGate.ts"
        code, out = r.h(
            "api", "coverage-map", "ABC-1",
            "--path", unmapped,
            "--generate",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("GENERATED", out)
        updated = (root / "e2e" / "coverage-map.yaml").read_text()
        self.assertIn(unmapped, updated)
        # Rematch should now select app-config without listing unmapped
        code2, out2 = r.h(
            "api", "coverage-map", "ABC-1",
            "--path", unmapped,
        )
        self.assertEqual(code2, 0, out2)
        tags_line = next(line for line in out2.splitlines() if line.startswith("TAGS"))
        self.assertIn("app-config", tags_line)
        self.assertNotIn("UNMAPPED", out2)

    def test_upstream_area_excluded_unless_flag(self):
        r = self._repo_with_map()
        code, out = r.h(
            "api", "coverage-map", "ABC-1",
            "--path", "src/clients/ScanClient.ts",
        )
        self.assertEqual(code, 0, out)
        tags_line = next(line for line in out.splitlines() if line.startswith("TAGS"))
        self.assertNotIn("scan", tags_line.split()[1:])
        # Mapped by an upstream area → not unmapped (and must not be generated).
        self.assertNotIn("UNMAPPED", out)
        code2, out2 = r.h(
            "api", "coverage-map", "ABC-1",
            "--path", "src/clients/ScanClient.ts",
            "--include-upstream",
        )
        self.assertEqual(code2, 0, out2)
        tags2 = next(line for line in out2.splitlines() if line.startswith("TAGS")).split()[1:]
        self.assertIn("scan", tags2)

    def test_missing_map_is_skip(self):
        r = ApiRepo()
        self.addCleanup(r.close)
        code, out = r.h("api", "coverage-map", "ABC-1", "--path", "src/x.ts")
        self.assertEqual(code, 0, out)
        self.assertIn("skipped", out.lower())

    def test_missing_map_generate_creates_map(self):
        r = ApiRepo()
        self.addCleanup(r.close)
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        code, out = r.h(
            "api", "coverage-map", "ABC-1",
            "--path", "src/brand/new.ts",
            "--generate",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("GENERATED", out)
        map_path = root / "e2e" / "coverage-map.yaml"
        self.assertTrue(map_path.is_file(), out)
        self.assertIn("src/brand/new.ts", map_path.read_text())

    def test_changed_since_uses_git_diff(self):
        r = self._repo_with_map()
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        (root / "src" / "lib").mkdir(parents=True, exist_ok=True)
        (root / "src" / "lib" / "requireFeature.ts").write_text("export const x = 1\n")
        r.commit("src/lib/requireFeature.ts", msg="feat")
        code, out = r.h(
            "api", "coverage-map", "ABC-1",
            "--changed-since", "origin/main",
        )
        self.assertEqual(code, 0, out)
        tags = next(line for line in out.splitlines() if line.startswith("TAGS")).split()[1:]
        self.assertIn("app-config", tags)


FAKE_VITEST = Path(__file__).resolve().parent / "fake_vitest.py"


class E2eRunner(unittest.TestCase):
    """Ticket 15: harness api e2e — select tags, ensure-dev, seed, vitest (deep-dive §8.3)."""

    def _repo(self, *, seed: str | None = None, map_text: str = SAMPLE_COVERAGE_MAP) -> Repo:
        r = ApiRepo()
        self.addCleanup(r.close)
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        (root / "e2e").mkdir(parents=True, exist_ok=True)
        (root / "e2e" / "vitest.config.ts").write_text("export default {}\n")
        (root / "e2e" / "coverage-map.yaml").write_text(map_text)
        cfg = r.main / ".harness" / "config.toml"
        e2e_cmd = f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_VITEST))}"
        insert = f"e2e = {json.dumps(e2e_cmd)}\n"
        if seed is not None:
            insert += f"seed = {json.dumps(seed)}\n"
        cfg.write_text(cfg.read_text().replace("[api]\n", f"[api]\n{insert}", 1))
        return r

    def test_refuses_remote(self):
        r = self._repo()
        code, out = r.h("api", "e2e", "ABC-1", "--remote")
        self.assertNotEqual(code, 0, out)
        self.assertIn("remote", out.lower())

    def test_missing_config_is_skip(self):
        r = ApiRepo()
        self.addCleanup(r.close)
        code, out = r.h("api", "e2e", "ABC-1", "--path", "src/index.ts")
        self.assertEqual(code, 0, out)
        self.assertIn("skipped", out.lower())

    def test_runs_server_seed_and_vitest_with_tags_and_junit(self):
        marker_name = "e2e-seed.flag"
        seed_body = (
            f"from pathlib import Path; Path({marker_name!r}).write_text('seeded'); print('seeded')"
        )
        seed_cmd = f"{shlex.quote(sys.executable)} -c {shlex.quote(seed_body)}"
        r = self._repo(seed=seed_cmd)
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        marker = root / "fake-vitest.json"
        r.env = {**r.env, "FAKE_VITEST_MARKER": str(marker)}
        code, out = r.h(
            "api", "e2e", "ABC-1",
            "--path", "src/lib/requireFeature.ts",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("SERVER up", out)
        self.assertIn("SEEDED", out)
        self.assertIn("E2E", out)
        self.assertTrue((root / marker_name).is_file(), out)
        self.assertTrue(marker.is_file(), out)
        payload = json.loads(marker.read_text())
        argv = payload["argv"]
        self.assertIn("run", argv)
        self.assertIn("--retry=1", argv)
        self.assertIn("--config", argv)
        self.assertIn("e2e/vitest.config.ts", argv)
        self.assertIn("--outputFile", argv)
        out_idx = argv.index("--outputFile")
        junit = Path(argv[out_idx + 1])
        self.assertEqual(junit, r.run_dir / "verify" / "e2e" / "junit.xml")
        self.assertTrue(junit.is_file(), out)
        self.assertIn("-t", argv)
        t_idx = argv.index("-t")
        tag_re = argv[t_idx + 1]
        self.assertIn("smoke", tag_re)
        # re.escape may turn '-' into '\-'; either form is fine
        self.assertTrue("app-config" in tag_re or r"app\-config" in tag_re, tag_re)
        self.assertIn("lend", tag_re)
        self.assertNotIn("scan", tag_re)
        port = r.h("state", "ABC-1", "--get", "api_port")[1].strip()
        self.assertEqual(payload["BASE_URL"], f"http://127.0.0.1:{port}")
        log = (r.run_dir / "logs" / "api-e2e.log").read_text()
        self.assertNotIn(TOKEN, log)
        # redact_auth collapses "Authorization: Bearer <token>" (Bearer + value scrubbed)
        self.assertRegex(log, r"Authorization:\s+\*+")
        r.h("api", "server", "stop", "ABC-1")

    def test_include_upstream_and_include_tags(self):
        r = self._repo()
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        marker = root / "fake-vitest.json"
        r.env = {**r.env, "FAKE_VITEST_MARKER": str(marker)}
        code, out = r.h(
            "api", "e2e", "ABC-1",
            "--path", "src/clients/ScanClient.ts",
            "--include-upstream",
            "--include-tags", "extra",
        )
        self.assertEqual(code, 0, out)
        tag_re = json.loads(marker.read_text())["argv"]
        t = tag_re[tag_re.index("-t") + 1]
        self.assertIn("scan", t)
        self.assertIn("extra", t)
        self.assertIn("smoke", t)
        r.h("api", "server", "stop", "ABC-1")

    def test_spec_limits_files(self):
        r = self._repo()
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        marker = root / "fake-vitest.json"
        r.env = {**r.env, "FAKE_VITEST_MARKER": str(marker)}
        code, out = r.h(
            "api", "e2e", "ABC-1",
            "--path", "src/index.ts",
            "--spec", "e2e/specs/smoke.e2e.ts",
        )
        self.assertEqual(code, 0, out)
        argv = json.loads(marker.read_text())["argv"]
        self.assertIn("e2e/specs/smoke.e2e.ts", argv)
        r.h("api", "server", "stop", "ABC-1")

    def test_flake_pass_on_retry(self):
        r = self._repo()
        r.env = {**r.env, "FAKE_VITEST_FLAKE": "1"}
        code, out = r.h("api", "e2e", "ABC-1", "--path", "src/index.ts")
        self.assertEqual(code, 0, out)
        self.assertIn("FLAKE-PASS", out)
        self.assertIn("FLAKY smoke path works (api e2e)", out)
        r.h("api", "server", "stop", "ABC-1")

    def test_vitest_failure_exits_nonzero(self):
        r = self._repo()
        r.env = {**r.env, "FAKE_VITEST_EXIT": "7"}
        code, out = r.h("api", "e2e", "ABC-1", "--path", "src/index.ts")
        self.assertNotEqual(code, 0, out)
        self.assertIn("api-e2e.log", out)
        # Progress from earlier steps must still be visible on failure.
        self.assertIn("TAGS", out)
        self.assertIn("SERVER up", out)
        # Server may still be up after e2e fail — stop for cleanup.
        r.h("api", "server", "stop", "ABC-1")


class LiveUpstreamProbe(unittest.TestCase):
    """Ticket 17: harness api probe — deep-dive §8.4 live calls with redacted auth."""

    def _repo(self, *server_flags: str) -> Repo:
        """ApiRepo whose fake server gets extra flags (redirect / long body)."""
        flags = " ".join(server_flags)
        r = Repo(test_cmd=_localhost_cmd())
        self.addCleanup(r.close)
        cfg = r.main / ".harness" / "config.toml"
        server = (
            f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_SERVER))} "
            f"--port {{port}} --echo-auth --require-auth{(' ' + flags) if flags else ''}"
        )
        api_block = f"""
[adapter]
name = "api"

[api]
server = {json.dumps(server)}
redact_env = ["API_BEARER_TOKEN"]
"""
        cfg.write_text(cfg.read_text().replace("[repo]", api_block + "\n[repo]"))
        r.env = {**r.env, "API_BEARER_TOKEN": TOKEN}
        r.h("init", "ABC-1")
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.addCleanup(lambda: r.h("api", "server", "stop", "ABC-1"))
        return r

    def test_probe_path_saves_json_and_calls_md_redacted(self):
        r = self._repo()
        code, out = r.h("api", "probe", "ABC-1", "/", "--save", "A1")
        self.assertEqual(code, 0, out)
        self.assertIn("PROBE", out)
        self.assertNotIn(TOKEN, out)
        calls_dir = r.run_dir / "verify" / "calls"
        saved = calls_dir / "A1.json"
        self.assertTrue(saved.is_file(), out)
        payload = json.loads(saved.read_text())
        self.assertEqual(payload["status"], 200)
        self.assertIn("request", payload)
        self.assertNotIn(TOKEN, saved.read_text())
        md = (r.run_dir / "verify" / "calls.md").read_text()
        self.assertIn("A1", md)
        self.assertIn("200", md)
        self.assertNotIn(TOKEN, md)
        self.assertIn("***", md)

    def test_probe_sends_bearer_from_redact_env(self):
        r = self._repo()
        # Fake server echoes Authorization when --echo-auth is set.
        code, out = r.h("api", "probe", "ABC-1", "/", "--save", "A1")
        self.assertEqual(code, 0, out)
        body = json.loads((r.run_dir / "verify" / "calls" / "A1.json").read_text())["body"]
        # Redacted body still shows Bearer was present (value scrubbed).
        self.assertIn("Bearer", body)
        self.assertNotIn(TOKEN, body)
        self.assertIn("***", body)

    def test_probe_refuses_secret_bearing_non_https_remote(self):
        r = self._repo()
        code, out = r.h(
            "api", "probe", "ABC-1",
            "http://example.com/secret",
            "--save", "A1",
        )
        self.assertNotEqual(code, 0, out)
        self.assertRegex(out.lower(), r"localhost|https")
        self.assertFalse((r.run_dir / "verify" / "calls" / "A1.json").exists())

    def test_probe_allows_explicit_localhost_url(self):
        r = self._repo()
        port = r.h("state", "ABC-1", "--get", "api_port")[1].strip()
        code, out = r.h(
            "api", "probe", "ABC-1",
            f"http://127.0.0.1:{port}/",
            "--save", "A2",
        )
        self.assertEqual(code, 0, out)
        self.assertTrue((r.run_dir / "verify" / "calls" / "A2.json").is_file(), out)

    def test_probe_calls_md_truncates_body_to_40_lines(self):
        r = self._repo("--body-lines", "60")
        code, out = r.h("api", "probe", "ABC-1", "/long", "--save", "A1")
        self.assertEqual(code, 0, out)
        md = (r.run_dir / "verify" / "calls.md").read_text()
        # Header lines + status + at most 40 body lines.
        body_section = md.split("status: 200\n", 1)[1].rstrip()
        self.assertEqual(len(body_section.splitlines()), 40, md)
        self.assertIn("line-0", md)
        self.assertIn("line-39", md)
        self.assertNotIn("line-40", md)
        # Full body still in the JSON artifact (redacted), only calls.md is clipped.
        full = json.loads((r.run_dir / "verify" / "calls" / "A1.json").read_text())["body"]
        self.assertIn("line-59", full)

    def test_probe_refuses_redirect_when_secret_present(self):
        r = self._repo("--redirect", "http://example.com/leaked")
        code, out = r.h("api", "probe", "ABC-1", "/redirect", "--save", "A1")
        self.assertNotEqual(code, 0, out)
        self.assertIn("redirect", out.lower())
        self.assertNotIn(TOKEN, out)
        self.assertFalse((r.run_dir / "verify" / "calls" / "A1.json").exists())


class ProbeResponseSchema(unittest.TestCase):
    """Ticket 18: harness api probe --schema validates saved JSON body (deep-dive §8.4)."""

    SHAPE_SCHEMA = {
        "type": "object",
        "required": ["ok", "id", "name"],
        "properties": {
            "ok": {"type": "boolean"},
            "id": {"type": "integer"},
            "name": {"type": "string"},
        },
        "additionalProperties": False,
    }

    def _repo(self) -> Repo:
        r = Repo(test_cmd=_localhost_cmd())
        self.addCleanup(r.close)
        cfg = r.main / ".harness" / "config.toml"
        server = (
            f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_SERVER))} "
            f"--port {{port}} --echo-auth --require-auth"
        )
        api_block = f"""
[adapter]
name = "api"

[api]
server = {json.dumps(server)}
redact_env = ["API_BEARER_TOKEN"]
"""
        cfg.write_text(cfg.read_text().replace("[repo]", api_block + "\n[repo]"))
        r.env = {**r.env, "API_BEARER_TOKEN": TOKEN}
        r.h("init", "ABC-1")
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.addCleanup(lambda: r.h("api", "server", "stop", "ABC-1"))
        return r

    def _write_schema(self, r: Repo, schema: dict, name: str = "shape.schema.json") -> Path:
        path = r.root / name
        path.write_text(json.dumps(schema) + "\n")
        return path

    def test_validate_json_schema_match_and_mismatch_unit(self):
        errs = api.validate_json_schema({"ok": True, "id": 1, "name": "x"}, self.SHAPE_SCHEMA)
        self.assertEqual(errs, [])
        errs = api.validate_json_schema({"ok": True, "id": "nope", "name": "x"}, self.SHAPE_SCHEMA)
        self.assertTrue(any("id" in e for e in errs), errs)
        errs = api.validate_json_schema({"ok": True, "id": 1, "name": "x", "extra": 1}, self.SHAPE_SCHEMA)
        self.assertTrue(any("additional" in e.lower() for e in errs), errs)
        # Same-document $ref (OpenAPI components / definitions).
        ref_schema = {
            "components": {
                "schemas": {
                    "Item": {
                        "type": "object",
                        "required": ["id"],
                        "properties": {"id": {"type": "integer"}},
                    }
                }
            },
            "$ref": "#/components/schemas/Item",
        }
        self.assertEqual(api.validate_json_schema({"id": 3}, ref_schema), [])
        bad_ref = api.validate_json_schema({"id": "x"}, ref_schema)
        self.assertTrue(any("id" in e for e in bad_ref), bad_ref)
        # Unknown type names must not silently pass.
        unk = api.validate_json_schema("x", {"type": "objet"})
        self.assertTrue(any("unknown type" in e for e in unk), unk)
        # Circular $ref must not recurse forever.
        cyclic = {
            "definitions": {
                "A": {"$ref": "#/definitions/A"},
            },
            "$ref": "#/definitions/A",
        }
        cyc = api.validate_json_schema({}, cyclic)
        self.assertTrue(any("circular" in e for e in cyc), cyc)
        # items + enum.
        self.assertEqual(
            api.validate_json_schema(
                ["a", "b"],
                {"type": "array", "items": {"type": "string", "enum": ["a", "b"]}},
            ),
            [],
        )
        enum_errs = api.validate_json_schema(
            ["a", "z"],
            {"type": "array", "items": {"type": "string", "enum": ["a", "b"]}},
        )
        self.assertTrue(any("enum" in e for e in enum_errs), enum_errs)

    def test_probe_schema_match_prints_ok(self):
        r = self._repo()
        schema = self._write_schema(r, self.SHAPE_SCHEMA)
        code, out = r.h(
            "api", "probe", "ABC-1", "/shape",
            "--save", "A1", "--schema", str(schema.name),
        )
        self.assertEqual(code, 0, out)
        self.assertIn("SCHEMA ok", out)
        self.assertTrue((r.run_dir / "verify" / "calls" / "A1.json").is_file())
        self.assertFalse((r.run_dir / "verify" / "calls" / "A1.schema.txt").exists())
        md = (r.run_dir / "verify" / "calls.md").read_text()
        self.assertIn("SCHEMA ok", md)

    def test_probe_schema_mismatch_writes_errors_and_fails(self):
        r = self._repo()
        bad = {
            "type": "object",
            "required": ["ok", "missing_field"],
            "properties": {
                "ok": {"type": "boolean"},
                "missing_field": {"type": "string"},
            },
        }
        schema = self._write_schema(r, bad, "bad.schema.json")
        code, out = r.h(
            "api", "probe", "ABC-1", "/shape",
            "--save", "A2", "--schema", str(schema.name),
        )
        self.assertNotEqual(code, 0, out)
        self.assertRegex(out, r"SCHEMA", out)
        err_path = r.run_dir / "verify" / "calls" / "A2.schema.txt"
        self.assertTrue(err_path.is_file(), out)
        err_text = err_path.read_text()
        self.assertIn("missing_field", err_text)
        self.assertNotIn(TOKEN, err_text)
        self.assertNotIn(TOKEN, out)
        # Call body still saved for evidence.
        self.assertTrue((r.run_dir / "verify" / "calls" / "A2.json").is_file())
        md = (r.run_dir / "verify" / "calls.md").read_text()
        self.assertIn("SCHEMA fail", md)

    def test_probe_schema_rejects_non_json_body(self):
        r = self._repo()
        schema = self._write_schema(r, self.SHAPE_SCHEMA)
        code, out = r.h(
            "api", "probe", "ABC-1", "/shape-text",
            "--save", "A3", "--schema", str(schema.name),
        )
        self.assertNotEqual(code, 0, out)
        err_path = r.run_dir / "verify" / "calls" / "A3.schema.txt"
        self.assertTrue(err_path.is_file(), out)
        self.assertRegex(err_path.read_text().lower(), r"json")

    def test_probe_without_schema_unchanged(self):
        r = self._repo()
        code, out = r.h("api", "probe", "ABC-1", "/shape", "--save", "A4")
        self.assertEqual(code, 0, out)
        self.assertNotIn("SCHEMA", out)
        self.assertFalse((r.run_dir / "verify" / "calls" / "A4.schema.txt").exists())

    def test_probe_missing_schema_file_fails_before_call_artifact(self):
        r = self._repo()
        code, out = r.h(
            "api", "probe", "ABC-1", "/shape",
            "--save", "A5", "--schema", "missing.schema.json",
        )
        self.assertNotEqual(code, 0, out)
        self.assertRegex(out.lower(), r"schema not found|not found")
        self.assertFalse((r.run_dir / "verify" / "calls" / "A5.json").exists())


class ProbeNegativesFromDiff(unittest.TestCase):
    """Ticket 19: --negatives companion auth/validation calls gated by the diff (§8.4)."""

    def _repo(self, *server_extra: str) -> Repo:
        r = Repo(test_cmd=_localhost_cmd())
        self.addCleanup(r.close)
        cfg = r.main / ".harness" / "config.toml"
        extra = " ".join(server_extra)
        server = (
            f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_SERVER))} "
            f"--port {{port}} --echo-auth --require-auth{extra}"
        )
        api_block = f"""
[adapter]
name = "api"

[api]
server = {json.dumps(server)}
redact_env = ["API_BEARER_TOKEN"]
"""
        cfg.write_text(cfg.read_text().replace("[repo]", api_block + "\n[repo]"))
        r.env = {**r.env, "API_BEARER_TOKEN": TOKEN}
        r.h("init", "ABC-1")
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        self.addCleanup(lambda: r.h("api", "server", "stop", "ABC-1"))
        return r

    def test_classify_negative_paths_unit(self):
        auth, validation = api.classify_negative_paths(["src/lib/auth/middleware.ts"])
        self.assertTrue(auth)
        self.assertFalse(validation)
        auth, validation = api.classify_negative_paths(["src/lib/validateInput.ts"])
        self.assertFalse(auth)
        self.assertTrue(validation)
        auth, validation = api.classify_negative_paths([
            "src/auth/tokens.ts", "src/dto/user.dto.ts",
        ])
        self.assertTrue(auth)
        self.assertTrue(validation)
        auth, validation = api.classify_negative_paths(["README.md", "src/index.ts"])
        self.assertFalse(auth)
        self.assertFalse(validation)
        # Segment matching: authors / revalidate must not false-trigger.
        auth, validation = api.classify_negative_paths(["src/authors/list.ts"])
        self.assertFalse(auth)
        self.assertFalse(validation)
        auth, validation = api.classify_negative_paths([
            "src/app/api/revalidate/route.ts", "src/lib/invalidateCache.ts",
        ])
        self.assertFalse(auth)
        self.assertFalse(validation)

    def test_negatives_skipped_when_diff_unrelated(self):
        r = self._repo()
        code, out = r.h(
            "api", "probe", "ABC-1", "/",
            "--save", "A1", "--negatives", "--path", "README.md",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("PROBE A1", out)
        self.assertRegex(out, r"NEGATIVES skipped", out)
        self.assertTrue((r.run_dir / "verify" / "calls" / "A1.json").is_file())
        self.assertFalse((r.run_dir / "verify" / "calls" / "A1-noauth.json").exists())
        self.assertFalse((r.run_dir / "verify" / "calls" / "A1-bad.json").exists())

    def test_auth_negative_saves_noauth_and_expects_401(self):
        r = self._repo()
        code, out = r.h(
            "api", "probe", "ABC-1", "/",
            "--save", "A1", "--negatives", "--path", "src/middleware/auth.ts",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("PROBE A1", out)
        self.assertIn("PROBE A1-noauth", out)
        noauth = json.loads((r.run_dir / "verify" / "calls" / "A1-noauth.json").read_text())
        self.assertEqual(noauth["status"], 401)
        self.assertNotIn("Authorization", noauth["request"])
        self.assertNotIn(TOKEN, out)
        self.assertNotIn(TOKEN, noauth["body"])
        # Validation companion only for body methods.
        self.assertFalse((r.run_dir / "verify" / "calls" / "A1-bad.json").exists())
        md = (r.run_dir / "verify" / "calls.md").read_text()
        self.assertIn("## A1-noauth", md)

    def test_auth_negative_fails_when_endpoint_allows_anonymous(self):
        # Server without --require-auth → noauth returns 200 → FAIL.
        r = Repo(test_cmd=_localhost_cmd())
        self.addCleanup(r.close)
        cfg = r.main / ".harness" / "config.toml"
        server = (
            f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_SERVER))} "
            f"--port {{port}}"
        )
        api_block = f"""
[adapter]
name = "api"

[api]
server = {json.dumps(server)}
redact_env = ["API_BEARER_TOKEN"]
"""
        cfg.write_text(cfg.read_text().replace("[repo]", api_block + "\n[repo]"))
        r.env = {**r.env, "API_BEARER_TOKEN": TOKEN}
        r.h("init", "ABC-1")
        self.assertEqual(r.h("api", "server", "start", "ABC-1")[0], 0)
        self.addCleanup(lambda: r.h("api", "server", "stop", "ABC-1"))
        code, out = r.h(
            "api", "probe", "ABC-1", "/",
            "--save", "A1", "--negatives", "--path", "src/auth/guard.ts",
        )
        self.assertNotEqual(code, 0, out)
        self.assertRegex(out.lower(), r"401|403|noauth|auth", out)
        # Positive call still saved; noauth artifact saved for evidence.
        self.assertTrue((r.run_dir / "verify" / "calls" / "A1.json").is_file())
        self.assertTrue((r.run_dir / "verify" / "calls" / "A1-noauth.json").is_file())

    def test_validation_negative_on_post_expects_422(self):
        r = self._repo()
        code, out = r.h(
            "api", "probe", "ABC-1", "/items",
            "--method", "POST",
            "--save", "A2",
            "--negatives",
            "--path", "src/lib/validateBody.ts",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("PROBE A2", out)
        self.assertIn("PROBE A2-bad", out)
        bad = json.loads((r.run_dir / "verify" / "calls" / "A2-bad.json").read_text())
        self.assertEqual(bad["status"], 422)
        self.assertIn("__harness_invalid", bad["request"] + bad.get("body", ""))
        self.assertFalse((r.run_dir / "verify" / "calls" / "A2-noauth.json").exists())

    def test_validation_negative_fails_when_invalid_body_accepted(self):
        # Server without POST /items handler quirk: use GET-shaped 200 server and force
        # a POST against `/` which always returns 200 → validation companion must fail.
        r = self._repo()
        code, out = r.h(
            "api", "probe", "ABC-1", "/",
            "--method", "POST",
            "--save", "A2b",
            "--negatives",
            "--path", "src/lib/validateBody.ts",
        )
        self.assertNotEqual(code, 0, out)
        self.assertRegex(out.lower(), r"400|422|bad|expected status", out)
        self.assertTrue((r.run_dir / "verify" / "calls" / "A2b.json").is_file())
        self.assertTrue((r.run_dir / "verify" / "calls" / "A2b-bad.json").is_file())
        bad = json.loads((r.run_dir / "verify" / "calls" / "A2b-bad.json").read_text())
        self.assertEqual(bad["status"], 200)

    def test_validation_negative_skipped_for_get(self):
        r = self._repo()
        code, out = r.h(
            "api", "probe", "ABC-1", "/",
            "--save", "A3", "--negatives", "--path", "src/validators/input.ts",
        )
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"NEGATIVES validation skipped", out)
        self.assertFalse((r.run_dir / "verify" / "calls" / "A3-bad.json").exists())
        self.assertFalse((r.run_dir / "verify" / "calls" / "A3-noauth.json").exists())

    def test_both_auth_and_validation_negatives(self):
        r = self._repo()
        code, out = r.h(
            "api", "probe", "ABC-1", "/items",
            "--method", "POST",
            "--save", "A4",
            "--negatives",
            "--path", "src/auth/requireAuth.ts",
            "--path", "src/lib/validateInput.ts",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("PROBE A4-noauth", out)
        self.assertIn("PROBE A4-bad", out)
        self.assertEqual(
            json.loads((r.run_dir / "verify" / "calls" / "A4-noauth.json").read_text())["status"],
            401,
        )
        self.assertEqual(
            json.loads((r.run_dir / "verify" / "calls" / "A4-bad.json").read_text())["status"],
            422,
        )

    def test_without_negatives_flag_unchanged(self):
        r = self._repo()
        code, out = r.h(
            "api", "probe", "ABC-1", "/",
            "--save", "A5", "--path", "src/auth/x.ts",
        )
        # --path without --negatives is refused (or ignored); either way no companion.
        # Prefer Usage so operators learn the flag pairing.
        self.assertNotEqual(code, 0, out)
        self.assertRegex(out.lower(), r"negatives")

    def test_negatives_from_changed_since(self):
        r = self._repo()
        root = Path(r.h("state", "ABC-1", "--get", "worktree")[1].strip())
        (root / "src" / "auth").mkdir(parents=True, exist_ok=True)
        (root / "src" / "auth" / "guard.ts").write_text("export const g = 1\n")
        r.commit("src/auth/guard.ts", msg="auth")
        code, out = r.h(
            "api", "probe", "ABC-1", "/",
            "--save", "A6", "--negatives", "--changed-since", "origin/main",
        )
        self.assertEqual(code, 0, out)
        self.assertIn("PROBE A6-noauth", out)
        self.assertTrue((r.run_dir / "verify" / "calls" / "A6-noauth.json").is_file())


class ContractDoneGate(unittest.TestCase):
    """Gap-closure 04: contract diff is a done gate; declared breaks must be listed."""

    def _openapi_repo(
        self, head_spec: dict, *, configure_openapi: bool = True, declarations: tuple[str, ...] = (),
        health: str = "",
    ) -> Repo:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        spec_path = Path(tmp.name) / "head-openapi.json"
        spec_path.write_text(json.dumps(head_spec))
        server = (
            f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_SERVER))} "
            f"--port {{port}} --openapi-file {shlex.quote(str(spec_path))} --require-auth"
        )
        contract = CONTRACT
        if declarations:
            contract = CONTRACT.rstrip() + "\n\n## Breaking changes\n" + "\n".join(declarations) + "\n"
        r = Repo(contract=contract)
        self.addCleanup(r.close)
        lines = [
            "[adapter]",
            'name = "api"',
            "",
            "[api]",
            f"server = {json.dumps(server)}",
            'redact_env = ["API_BEARER_TOKEN"]',
        ]
        if configure_openapi:
            lines.append('openapi = "/openapi.json"')
        if health:
            lines.append(f"health = {json.dumps(health)}")
        block = "\n".join(lines) + "\n"
        cfg = r.main / ".harness" / "config.toml"
        cfg.write_text(cfg.read_text().replace("[repo]", block + "\n[repo]"))
        r.env = {**r.env, "API_BEARER_TOKEN": TOKEN}
        code, out = r.h("init", "ABC-1")
        self.assertEqual(code, 0, out)
        return r

    def _handoff(self, r: Repo, *lines: str) -> None:
        decided = "\n".join(f"- {line}" for line in ("Kept the greeting lowercase.", *lines))
        (r.run_dir / "handoff.md").write_text(
            "# ABC-1 handoff\n\n"
            "## Needs you\n"
            "Nothing needs you from this run. It is claimed done, not yet verified.\n\n"
            "## Decided for you\n"
            f"{decided}\n"
        )

    def _diff(self, r: Repo, base: dict) -> tuple[int, str]:
        base_file = Path(r.tmp.name) / "base-openapi.json"
        base_file.write_text(json.dumps(base))
        code, out = r.h("api", "server", "start", "ABC-1")
        self.assertEqual(code, 0, out)
        try:
            return r.h("api", "contract-diff", "ABC-1", "--base", str(base_file))
        finally:
            r.h("api", "server", "stop", "ABC-1")

    def _deliver(self, r: Repo, head: str) -> None:
        self.assertEqual(r.h("lane", "ABC-1")[0], 0)
        self.assertEqual(r.h("review", "ABC-1", "record", "--file", r.review("fresh", head))[0], 0)
        self.assertEqual(r.h("checks", "ABC-1")[0], 0)
        self.assertEqual(
            r.h("prove", "ABC-1", "A1", "--method", "unit", "--cmd", PASSING_TEST)[0], 0,
        )
        self.assertEqual(
            r.h("prove", "ABC-1", "A2", "--method", "static", "--result", "pass", "--note", "README.md:1")[0],
            0,
        )
        (r.run_dir / "pr-body.md").write_text(PR_BODY)
        code, out = r.h(
            "pr", "ABC-1", "--title", "ABC-1: greeting", "--body-file", str(r.run_dir / "pr-body.md"),
        )
        self.assertEqual(code, 0, out)
        # The port ledger lands in the main checkout after init's tripwire snapshot.
        self.assertEqual(r.h("tripwire", "ABC-1", "snapshot")[0], 0)

    def test_no_contract_diff_for_final_build_fails_and_names_the_command(self):
        r = self._openapi_repo(HEAD_COMPATIBLE)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL api adapter gates", out)
        self.assertIn("no contract diff for the final build", out)
        self.assertIn("harness.py api contract-diff ABC-1", out)

    def test_undeclared_breaking_entry_fails_and_names_it(self):
        r = self._openapi_repo(HEAD_BREAKING)
        r.write("greet.py", "x = 1\n")
        r.commit("greet.py")
        code, out = self._diff(r, BASE_OPENAPI)
        self.assertEqual(code, 1, out)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL api adapter gates", out)
        self.assertIn("undeclared breaking change: removed POST /items", out)

    def test_schema_breaks_must_be_declared_by_their_stable_lines(self):
        removed = "GET /items response.200 name field removed"
        changed = "GET /items response.200 id type changed"
        base = _schema_op(response_props={"id": {"type": "string"}, "name": {"type": "string"}})
        head = _schema_op(response_props={"id": {"type": "integer"}})
        r = self._openapi_repo(head)
        r.write("greet.py", "x = 1\n")
        r.commit("greet.py")
        self._diff(r, base)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn(f"undeclared breaking change: {removed}", out)
        self.assertIn(f"undeclared breaking change: {changed}", out)

    def test_declared_breaks_listed_in_the_handoff_pass_done(self):
        removed = "GET /items response.200 name field removed"
        changed = "GET /items response.200 id type changed"
        base = _schema_op(response_props={"id": {"type": "string"}, "name": {"type": "string"}})
        head = _schema_op(response_props={"id": {"type": "integer"}})
        r = self._openapi_repo(head, declarations=(f"- {removed}", f"- {changed}"))
        (r.run_dir / "intent.md").write_text(INTENT)
        r.write("greet.py", 'def greet():\n    return "hi"\n')
        r.write("README.md", "demo\nSee greet.\n")
        head_sha = r.commit("greet.py", "README.md")
        code, out = self._diff(r, base)
        self.assertEqual(code, 1, out)
        stamp = r.run_dir / "verify" / "contract" / "build.txt"
        self.assertTrue(stamp.is_file(), "contract-diff stamps the build it ran against")
        # The API adapter has no fingerprint_extra hook. A git-excluded
        # .harness-port file does not change the tree, so the stamp is HEAD^{tree}.
        tree = r.sh("git", "-C", str(r.root), "rev-parse", "HEAD^{tree}")
        self.assertEqual(stamp.read_text().strip(), tree)
        self.assertNotEqual(tree, head_sha)
        self._deliver(r, head_sha)
        self._handoff(r, removed, changed)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 0, out)
        self.assertIn("PASS api adapter gates", out)
        self.assertNotIn("undeclared breaking change", out)
        self.assertNotIn("WARN declared break", out)

    def test_declared_break_omitted_from_handoff_fails(self):
        line = "removed POST /items"
        r = self._openapi_repo(HEAD_BREAKING, declarations=(line,))
        r.write("greet.py", "x = 1\n")
        r.commit("greet.py")
        self._diff(r, BASE_OPENAPI)
        self._handoff(r)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL api adapter gates", out)
        self.assertIn(f"declared break missing from handoff: {line}", out)

    def test_longer_path_in_the_handoff_does_not_list_the_shorter_break(self):
        short = "removed POST /items"
        longer = "removed POST /items/{id}"
        base = {
            "openapi": "3.0.0",
            "info": {"title": "demo", "version": "1"},
            "paths": {
                "/items": {"post": {"responses": {"201": {"description": "created"}}}},
                "/items/{id}": {"post": {"responses": {"200": {"description": "ok"}}}},
            },
        }
        head = {
            "openapi": "3.0.0",
            "info": {"title": "demo", "version": "2"},
            "paths": {
                "/items": {"get": {"responses": {"200": {"description": "ok"}}}},
                "/items/{id}": {"get": {"responses": {"200": {"description": "ok"}}}},
            },
        }
        r = self._openapi_repo(head, declarations=(short, longer))
        r.write("greet.py", "x = 1\n")
        r.commit("greet.py")
        code, out = self._diff(r, base)
        self.assertEqual(code, 1, out)
        self._handoff(r, longer)
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn(f"declared break missing from handoff: {short}", out)
        self.assertNotIn(f"declared break missing from handoff: {longer}", out)

    def test_declared_break_missing_from_diff_is_a_warning(self):
        line = "removed POST /items"
        r = self._openapi_repo(HEAD_COMPATIBLE, declarations=(f"- {line}",))
        r.write("greet.py", "x = 1\n")
        r.commit("greet.py")
        code, out = self._diff(r, BASE_OPENAPI)
        self.assertEqual(code, 0, out)
        self._handoff(r, line)
        code, out = r.h("done", "ABC-1")
        self.assertIn(f"WARN declared break not in diff: {line}", out)
        self.assertIn("PASS api adapter gates", out)
        self.assertNotIn("FAIL api adapter gates", out)

    def test_diff_stamped_on_an_older_build_does_not_count(self):
        r = self._openapi_repo(HEAD_COMPATIBLE)
        r.write("greet.py", 'def greet():\n    return "hi"\n')
        r.commit("greet.py")
        code, out = self._diff(r, BASE_OPENAPI)
        self.assertEqual(code, 0, out)
        r.write("greet.py", 'def greet():\n    return "hi!"\n')
        r.commit("greet.py", msg="edit")
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL api adapter gates", out)
        self.assertIn("no contract diff for the final build", out)
        self.assertIn("harness.py api contract-diff ABC-1", out)

    def test_clean_diff_with_no_declarations_passes_the_gate(self):
        r = self._openapi_repo(HEAD_COMPATIBLE)
        r.write("greet.py", "x = 1\n")
        r.commit("greet.py")
        code, out = self._diff(r, BASE_OPENAPI)
        self.assertEqual(code, 0, out)
        code, out = r.h("done", "ABC-1")
        self.assertIn("PASS api adapter gates", out)
        self.assertNotIn("FAIL api adapter gates", out)
        self.assertNotIn("WARN declared break", out)

    def test_repo_without_openapi_skips_the_gate(self):
        r = self._openapi_repo(HEAD_COMPATIBLE, configure_openapi=False)
        code, out = r.h("done", "ABC-1")
        self.assertIn("contract diff skipped: no OpenAPI configured", out)
        self.assertIn("PASS api adapter gates", out)
        self.assertNotIn("FAIL api adapter gates", out)
        self.assertNotIn("contract-diff", out)

    def test_a_health_path_is_not_a_contract(self):
        r = self._openapi_repo(HEAD_COMPATIBLE, configure_openapi=False, health="/health")
        out = r.h("done", "ABC-1")[1]
        self.assertIn("contract diff skipped: no OpenAPI configured", out)
        self.assertIn("PASS api adapter gates", out)

    def test_with_a_health_path_the_diff_still_reads_openapi(self):
        r = self._openapi_repo(HEAD_BREAKING, health="/health")
        code, out = self._diff(r, BASE_OPENAPI)
        self.assertEqual(code, 1, out)
        self.assertIn("removed POST /items", (r.run_dir / "verify" / "contract" / "breaking.txt").read_text())

    def test_openapi_file_in_the_worktree_counts_as_configured(self):
        r = self._openapi_repo(HEAD_COMPATIBLE, configure_openapi=False)
        (r.root / "openapi.json").write_text(json.dumps(BASE_OPENAPI))
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL api adapter gates", out)
        self.assertIn("harness.py api contract-diff ABC-1", out)
        self.assertNotIn("no OpenAPI configured", out)

    def test_contract_base_counts_as_configured(self):
        r = self._openapi_repo(HEAD_COMPATIBLE, configure_openapi=False)
        cfg = r.main / ".harness" / "config.toml"
        cfg.write_text(cfg.read_text().replace(
            'redact_env = ["API_BEARER_TOKEN"]',
            'redact_env = ["API_BEARER_TOKEN"]\ncontract_base = "base-openapi.json"',
        ))
        code, out = r.h("done", "ABC-1")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL api adapter gates", out)
        self.assertIn("harness.py api contract-diff ABC-1", out)
        self.assertNotIn("no OpenAPI configured", out)


if __name__ == "__main__":
    unittest.main()

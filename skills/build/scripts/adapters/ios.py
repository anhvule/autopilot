"""iOS stack adapter: Xcode detection, one simulator per run, mock backend, tx arming, design, PR-media and seed or OTP typing.

Core hooks: detect · count_tests · GATES (done gates) · check_method · doctor_checks · cleanup · fingerprint_extra · register
(the `harness.py ios …` commands).
"""
from __future__ import annotations

import contextlib
import fnmatch
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import core
from adapters.generic import count_tests as _count_tests, failure_class
from adapters.protocol import Adapter, Gate, Slot
from adapters.selectors import selected_tests

# XCTest prints "Executed N tests". A Swift Testing summary is "Test run with N tests".
# Both are summed, so the "Executed 0 tests" line xcodebuild still prints for a
# Swift Testing-only run does not hide the real count. Xcode 27.2 often prints
# neither summary: only `Test case '…' passed|failed on '…'` lines. Those count
# when no summary matched, once per quoted name, so a clone's repeat is one test.
# A configured regex replaces this pattern and is counted as written.
# The case alternative is non-capturing. generic.count_tests sums capture groups
# and returns 0 on a case-only log; only count_tests below counts the names.
DEFAULT_TESTS_RAN_REGEX = (
    r"(?:Executed |Test run with )(\d+) tests?"
    r"|Test case '[^']+' (?:passed|failed)\b"
)
_SUMMARY_COUNT = re.compile(r"(?:Executed |Test run with )(\d+) tests?")
_CASE_LINE = re.compile(r"Test case '([^']+)' (passed|failed)\b")
_CASE_ON = re.compile(r"Test case '([^']+)' (passed|failed) on '([^']*)'")
_CLONE = re.compile(r"Clone (\d+) of ")
# Ticket 03's scrubbed JAC-6 log. Doctor applies tests_ran_regex to this file
# on every run, so a pattern that only matches a summary line cannot pass.
XCODE27_FIXTURE_NAME = "xcode27-test-without-building.log"
XCODE27_FIXTURE = (Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "ios"
                   / XCODE27_FIXTURE_NAME)


def count_tests(regex: str, output: str) -> int:
    """Tests that ran. Summary numbers win; otherwise each distinct case counts once."""
    if regex != DEFAULT_TESTS_RAN_REGEX:
        return _count_tests(regex, output)
    summaries = [int(n) for n in _SUMMARY_COUNT.findall(output)]
    if summaries:
        return sum(summaries)
    return len({name for name, _status in _CASE_LINE.findall(output)})


def test_notes(output: str) -> list[str]:
    """What `checks` prints about parallel clones: their count and clone-only failures."""
    cases = _CASE_ON.findall(output)
    clones = {m[1] for _name, _status, where in cases if (m := _CLONE.match(where))}
    if not clones:
        return []
    failed: dict[str, list[str]] = {}
    for name, status, where in cases:
        if status == "failed":
            failed.setdefault(name, []).append(where)
    return [f"parallel clones: {len(clones)}"] + [
        f"clone-only failure: {name}" for name, places in failed.items()
        if all(_CLONE.match(where) for where in places)]


UI_DRIVER = "mobilebuildmcp@2.7.1"   # pinned; bump deliberately, then re-run the UI proofs once
UI_DRIVER_NAME = "mobilebuildmcp"
TX_ARM_MINUTES = 15
DEFAULT_UI_GLOBS = ["*View.swift", "*Screen.swift", "*ViewController.swift", "*.xib", "*.storyboard", "*.xcassets/*"]
DEFAULT_VALUE_WORDS = ["buy", "sell", "send", "pay", "confirm", "sign", "withdraw", "transfer", "deposit",
                       "swap", "approve", "purchase", "checkout", "subscribe", "place order", "submit order"]
DEFAULT_SECRET_WORDS = ["seed", "recovery phrase", "private key", "mnemonic", "otp"]
DEV_MENU_WORDS = ["dev menu", "developer menu", "debug menu"]
MOCK_SERVER = Path(__file__).resolve().parent / "ios_mock.py"


def simctl() -> list[str]:
    return shlex.split(os.environ.get("HARNESS_SIMCTL", "xcrun simctl"))


def ios_cfg(cfg: dict) -> dict:
    return {"device_type": "", "ui_globs": DEFAULT_UI_GLOBS, "value_words": DEFAULT_VALUE_WORDS,
            "pr_media": "branch", "mock_launch_args": "", "check_mock": "", "scheme": "", **cfg.get("ios", {})}


_XCODE_VERSION: str | None = None


def xcode_version() -> str:
    """Xcode version mixed into the build fingerprint.

    ``HARNESS_XCODE_VERSION`` wins when set, including in tests that have no Xcode.
    Only a successful ``xcodebuild -version`` is cached. A missing tool or a failed
    call is read again next time.
    """
    if "HARNESS_XCODE_VERSION" in os.environ:
        return os.environ["HARNESS_XCODE_VERSION"].strip()
    global _XCODE_VERSION
    if _XCODE_VERSION is not None:
        return _XCODE_VERSION
    if not shutil.which("xcodebuild"):
        return ""
    p = subprocess.run(["xcodebuild", "-version"], capture_output=True, text=True)
    if p.returncode != 0 or not p.stdout.strip():
        return ""
    _XCODE_VERSION = p.stdout.strip()
    return _XCODE_VERSION


def schemes_in_command(command: str) -> list[str]:
    """Arguments of every ``-scheme`` in a build command, quotes included as shlex reads them."""
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        return []
    found = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token == "-scheme" and i + 1 < len(tokens):
            found.append(tokens[i + 1])
            i += 2
            continue
        if token.startswith("-scheme="):
            found.append(token.split("=", 1)[1])
        i += 1
    return found


PIN_REL = ".harness/simulator-pin.json"
ENV_DEVICE = "HARNESS_SIM_DEVICE"
ENV_RUNTIME = "HARNESS_SIM_RUNTIME"


def fingerprint_extra(r) -> str:
    """Scheme, claimed simulator, pinned runtime and Xcode version.

    Core mixes this into the build fingerprint. ``[ios] scheme`` and every ``-scheme``
    in the typecheck and test commands all count, so a quoted name with a space is not
    truncated and changing either command stales proofs. The pinned runtime counts too,
    so a proof on one runtime is stale on another.
    """
    cfg = r.config
    explicit = str(ios_cfg(cfg).get("scheme") or "").strip()
    lines = [f"scheme={explicit}"]
    commands = cfg.get("commands") or {}
    for key in ("typecheck", "test"):
        for n, scheme in enumerate(schemes_in_command(str(commands.get(key) or ""))):
            lines.append(f"{key}.scheme.{n}={scheme}")
    lines.append(f"destination={str(r.state().get('sim_udid') or '').strip()}")
    lines.append(f"runtime={pinned_runtime(r.main)}")
    lines.append(f"xcode={xcode_version()}")
    return "\n".join(lines)


def load_pin(main: Path) -> dict | None:
    """Device and runtime ids from the pin file, with environment overrides.

    ``None`` when nothing names a pin. A file that is not an object, or a pin with
    only one of the two ids, raises ``ValueError``.
    """
    env_device = os.environ.get(ENV_DEVICE, "").strip()
    env_runtime = os.environ.get(ENV_RUNTIME, "").strip()
    file_device, file_runtime = "", ""
    path = main / PIN_REL
    if path.is_file() and not (env_device and env_runtime):
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError as e:
            raise ValueError(f"simulator pin {PIN_REL} is not JSON ({e})") from e
        if not isinstance(data, dict):
            raise ValueError(f"simulator pin {PIN_REL} must be a JSON object with device and runtime")
        file_device = str(data.get("device") or "").strip()
        file_runtime = str(data.get("runtime") or "").strip()
    device = env_device or file_device
    runtime = env_runtime or file_runtime
    if not device and not runtime:
        return None
    if not device or not runtime:
        raise ValueError(
            f"simulator pin needs both device and runtime ({ENV_DEVICE} and {ENV_RUNTIME} override {PIN_REL})")
    return {"device": device, "runtime": runtime}


def pinned_runtime(main: Path) -> str:
    """Runtime id mixed into the build fingerprint. Invalid JSON still changes the hash."""
    try:
        pin = load_pin(main)
    except ValueError as e:
        return f"invalid:{e}"
    return "" if not pin else pin["runtime"]


# ---------------------------------------------------------------- detect

def _find(root: Path, pattern: str, depth: int = 2) -> list[Path]:
    out = []
    for p in sorted(root.glob(pattern)) + sorted(root.glob(f"*/{pattern}"))[: 50 if depth > 1 else 0]:
        if ".build" in p.parts or "Pods" in p.parts or p.name.startswith("."):
            continue
        out.append(p)
    return out


# What `build --investigate` most often needs to read from production (harness-init offers it).
PROBE_SUGGESTION = {"crashes": "scripts/probe-crashes.sh {query}"}


def detect(root: Path) -> dict:
    workspaces = [w for w in _find(root, "*.xcworkspace") if w.parent.suffix != ".xcodeproj"]
    projects = _find(root, "*.xcodeproj")
    container = workspaces[0] if workspaces else projects[0] if projects else None
    if not container:
        from adapters import generic
        return generic.detect(root)
    flag = "-workspace" if container.suffix == ".xcworkspace" else "-project"
    rel = container.relative_to(root)
    schemes = sorted({s.stem for s in root.glob("**/xcshareddata/xcschemes/*.xcscheme")
                      if "Pods" not in s.parts and ".build" not in s.parts})
    name = container.stem
    scheme = name if name in schemes else next((s for s in schemes if not s.endswith("Tests")), name)
    plans = [p for p in root.glob("**/*.xctestplan") if "Pods" not in p.parts]
    plan = f" -testPlan {shlex.quote(plans[0].stem)}" if plans else ""
    dest = "-destination 'platform=iOS Simulator,id={sim}'"
    base = f"{flag} {shlex.quote(str(rel))} -scheme {shlex.quote(scheme)} {dest}"
    lint = []
    if (root / ".swiftlint.yml").exists():
        lint.append("swiftlint lint --quiet")
    if (root / ".swiftformat").exists():
        lint.append("swiftformat --lint .")
    setup = []
    if (root / "project.yml").exists():
        setup.append("xcodegen generate")
    if (root / "Podfile").exists():
        setup.append("pod install")
    if list(root.glob("**/Package.resolved")):
        setup.append(f"xcodebuild -resolvePackageDependencies {flag} {shlex.quote(str(rel))} -scheme {shlex.quote(scheme)}")
    return {"stack": "ios", "runner": "xctest", "scheme": scheme, "container": str(rel), "schemes": schemes,
            "setup": " && ".join(setup),
            "typecheck": f"xcodebuild build-for-testing {base} -quiet",
            "lint": " && ".join(lint),
            "test": f"xcodebuild test-without-building {base}{plan}",
            # One pattern, so config can replace the whole thing. Summary numbers are
            # summed. With no summary line, distinct `Test case '…' passed|failed`
            # lines count instead. See count_tests.
            "tests_ran_regex": DEFAULT_TESTS_RAN_REGEX}


# ---------------------------------------------------------------- simulator: one per run

def sim_json(*args: str) -> dict:
    p = subprocess.run([*simctl(), "list", *args, "-j"], capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(f"simctl list {' '.join(args)} failed: {p.stderr.strip()}")
    return json.loads(p.stdout)


def pick_device(cfg: dict) -> tuple[str, str, str]:
    """Newest installed runtime and a matching iPhone, for the suggested pin only.

    Claim does not use this. A run's simulator comes from the pin, never from a version sort.
    """
    runtimes = installed_runtimes()
    if not runtimes:
        raise RuntimeError("no available iOS simulator runtime (Xcode → Settings → Components)")
    rt = max(runtimes, key=lambda x: [int(n) for n in re.findall(r"\d+", x.get("version", "0"))])
    phones = [d for d in rt.get("supportedDeviceTypes", []) if d.get("productFamily") == "iPhone"]
    if not phones:
        raise RuntimeError(f"runtime {rt.get('version')} supports no iPhone")
    want = ios_cfg(cfg)["device_type"]
    # A named device is a preference, not a gate: fall back instead of stopping.
    dev = next((d for d in phones if d["name"] == want), None) or \
        next((d for d in phones if d["name"].endswith(" Pro")), phones[0])
    return rt["identifier"], dev["identifier"], dev["name"]


def installed_runtimes() -> list[dict]:
    return [rt for rt in sim_json("runtimes")["runtimes"]
            if rt.get("isAvailable") and str(rt.get("identifier", "")).startswith(
                "com.apple.CoreSimulator.SimRuntime.iOS")]


def pin_problem(cfg: dict, main: Path) -> str:
    """Empty when the pin names an installed runtime and a device that runtime supports."""
    try:
        pin = load_pin(main)
    except ValueError as e:
        return str(e)
    if pin is None:
        try:
            runtime, device, name = pick_device(cfg)
        except Exception as e:
            return f"no simulator pin ({PIN_REL}): {e}"
        suggestion = json.dumps({"device": device, "runtime": runtime})
        return (f"no simulator pin ({PIN_REL}). "
                f"Suggested pin (newest installed runtime, device {name}): {suggestion}")
    match = next((rt for rt in installed_runtimes() if rt.get("identifier") == pin["runtime"]), None)
    if match is None:
        return f"simulator pin runtime {pin['runtime']} is not installed"
    dev = next((d for d in match.get("supportedDeviceTypes") or []
                if d.get("identifier") == pin["device"]), None)
    if dev is None:
        return f"simulator pin device {pin['device']} is not supported by runtime {pin['runtime']}"
    return ""


def claimed_device(cfg: dict, main: Path) -> tuple[str, str, str]:
    """(runtime id, device type id, device type name) from the pin. Never the newest runtime."""
    problem = pin_problem(cfg, main)
    if problem:
        raise RuntimeError(problem)
    pin = load_pin(main)
    if not pin:
        raise RuntimeError(f"no simulator pin ({PIN_REL})")
    match = next((rt for rt in installed_runtimes() if rt.get("identifier") == pin["runtime"]), None)
    if match is None:
        raise RuntimeError(f"simulator pin runtime {pin['runtime']} is not installed")
    dev = next((d for d in match.get("supportedDeviceTypes") or []
                if d.get("identifier") == pin["device"]), None)
    if dev is None:
        raise RuntimeError(
            f"simulator pin device {pin['device']} is not supported by runtime {pin['runtime']}")
    return pin["runtime"], pin["device"], str(dev.get("name") or pin["device"])


def claimed_sim_problem(r) -> str:
    """Empty, or why checks, prove and done must not treat this simulator as the pin's runtime."""
    udid = str(r.state().get("sim_udid") or "").strip()
    if not udid:
        return ""
    try:
        actual = simulator_runtime(udid)
    except RuntimeError as e:
        return f"cannot read claimed simulator {udid}: {e}"
    if not actual:
        return ""
    try:
        pin = load_pin(r.main)
    except ValueError as e:
        return str(e)
    if not pin or actual == pin["runtime"]:
        return ""
    return (f"claimed simulator is on {actual}, pin says {pin['runtime']}; "
            f"`harness ios sim release {r.key}` and claim again")


def sim_exists(udid: str) -> bool:
    return simulator_runtime(udid) != ""


def simulator_runtime(udid: str) -> str:
    """Runtime id of a created simulator. The device field wins; the list key is the fallback."""
    devices = sim_json("devices")["devices"]
    for runtime, group in devices.items():
        for dev in group:
            if dev.get("udid") == udid:
                return str(dev.get("runtime") or runtime)
    return ""


def cmd_sim(a) -> int:
    r = core.Run(a.key).require()
    s = r.state()
    if a.action == "status":
        print(f"SIM {s.get('sim_udid') or 'none'} {s.get('sim_name', '')}")
        return 0
    if a.action == "release":
        for line in release_sim(r):
            print(line)
        return 0
    if s.get("sim_udid") and sim_exists(s["sim_udid"]):
        problem = pin_problem(r.config, r.main) or claimed_sim_problem(r)
        if problem:
            raise core.Fail(problem)
        subprocess.run([*simctl(), "boot", s["sim_udid"]], capture_output=True)
        print(f"SIM {s['sim_udid']} {s.get('sim_name', '')} (already claimed)")
        return 0
    try:
        runtime, devtype, devname = claimed_device(r.config, r.main)
    except RuntimeError as e:
        raise core.Fail(str(e)) from e
    name = f"harness-{r.key}"
    p = subprocess.run([*simctl(), "create", name, devtype, runtime], capture_output=True, text=True)
    if p.returncode:
        raise core.Usage(f"simctl create failed: {p.stderr.strip()}")
    udid = p.stdout.strip().splitlines()[-1]
    subprocess.run([*simctl(), "boot", udid], capture_output=True)
    r.set(sim_udid=udid, sim_name=f"{devname} ({runtime.rsplit('.', 1)[-1]})")
    r.journal("decided", f"simulator {devname} {udid}")
    print(f"SIM {udid} {devname}")
    return 0


def release_sim(r) -> list[str]:
    udid = r.state().get("sim_udid")
    if not udid:
        return []
    subprocess.run([*simctl(), "shutdown", udid], capture_output=True)
    subprocess.run([*simctl(), "delete", udid], capture_output=True)
    r.set(sim_udid="", sim_name="")
    return [f"RELEASED simulator {udid}"]


# ---------------------------------------------------------------- mock backend

def mock_alive(pid: str) -> bool:
    try:
        os.kill(int(pid), 0)
        return True
    except (ValueError, ProcessLookupError, PermissionError):
        return False


def stop_mock(r) -> list[str]:
    pid = r.state().get("mock_pid")
    if pid and mock_alive(pid):
        os.kill(int(pid), signal.SIGTERM)
        for _ in range(20):
            if not mock_alive(pid):
                break
            time.sleep(0.1)
    if pid:
        r.set(mock_pid="", mock_port="", mock_scenario="")
        return [f"STOPPED mock (pid {pid})"]
    return []


def cmd_mock(a) -> int:
    r = core.Run(a.key).require()
    s = r.state()
    if a.action == "status":
        alive = s.get("mock_pid") and mock_alive(s["mock_pid"])
        print(f"MOCK {'up' if alive else 'down'} scenario={s.get('mock_scenario') or '-'} port={s.get('mock_port') or '-'}")
        return 0
    if a.action == "stop":
        print("\n".join(stop_mock(r)) or "MOCK not running")
        return 0
    if a.action == "args":
        args = ios_cfg(r.config)["mock_launch_args"]
        if not args:
            raise core.Usage("set [ios] mock_launch_args in .harness/config.toml, e.g. "
                          "\"-HarnessBaseURL http://127.0.0.1:{mock_port}\"")
        print(core.expand(args, r))
        return 0
    if not a.scenario:
        raise core.Usage("mock start needs a scenario name (a folder in .harness/mock/)")
    requests = r.dir / "verify" / "mock-requests.jsonl"
    port = start_mock(r, a.scenario, r.main, requests)
    r.journal("decided", f"mock {a.scenario} on port {port}")
    print(f"MOCK up scenario={a.scenario} port={port} requests→ {requests}")
    return 0


def start_mock(r, scenario: str, root: Path, requests: Path) -> int:
    """Serve the scenario pack under `root` for this run. Returns the port."""
    pack = root / ".harness" / "mock" / scenario
    if not (pack / "routes.json").exists():
        raise core.Usage(f"no scenario pack at {pack}/routes.json")
    stop_mock(r)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    log = open(r.dir / "logs" / "mock.log", "a")
    proc = subprocess.Popen([sys.executable, "-I", str(MOCK_SERVER), "--pack", str(pack), "--port", str(port),
                             "--log", str(requests)],
                            stdout=log, stderr=log, start_new_session=True)
    for _ in range(50):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.1)
    else:
        proc.kill()
        raise core.Fail(f"mock server did not come up → {r.dir / 'logs' / 'mock.log'}")
    r.set(mock_pid=str(proc.pid), mock_port=str(port), mock_scenario=scenario)
    return port


def serves(config: dict, method: str) -> bool:
    """Adapter hook: whether `server` can start what a Proof of this method calls."""
    return method.startswith("mock:")


@contextlib.contextmanager
def server(r, method: str):
    """Adapter hook: the mock backend for a `mock:<scenario>` Proof, for as long as the block lasts.

    The pack comes from the tree itself; a Team repo keeps it out of git, so there it is the main checkout's.
    """
    scenario = method.split(":", 1)[1]
    held = (r.root / ".harness" / "mock" / scenario / "routes.json").is_file()
    try:
        start_mock(r, scenario, r.root if held else r.main, r.dir / "logs" / "mock-requests.jsonl")
        yield
    finally:
        stop_mock(r)


# ---------------------------------------------------------------- tx arming (read by the tap guard)

def tx_armed(state: dict) -> bool:
    at = state.get("tx_armed_at", "")
    try:
        return bool(state.get("tx_armed")) and time.time() - float(at) < TX_ARM_MINUTES * 60
    except ValueError:
        return False


def cmd_tx(a) -> int:
    r = core.Run(a.key).require()
    if a.action == "disarm":
        r.set(tx_armed="", tx_armed_at="", tx_account="")
        print("TX disarmed")
        return 0
    items = {i["id"]: i for i in core.parse_intent(r.dir / "intent.md")}
    if items.get(a.item, {}).get("method") != "tx":
        raise core.Fail(f"{a.item} is not a [tx] item in intent.md: value-moving taps are armed only for a tx proof")
    if not a.account:
        raise core.Usage("--account names the test account the value moves on")
    r.set(tx_armed=a.item, tx_armed_at=time.time(), tx_account=a.account)
    r.journal("decided", f"tx armed for {a.item} on test account {a.account} (one tap, {TX_ARM_MINUTES} min ceiling)")
    print(f"TX armed for {a.item} on {a.account}: one tap, {TX_ARM_MINUTES} min ceiling")
    return 0


# ---------------------------------------------------------------- design review record

def cmd_design(a) -> int:
    r = core.Run(a.key).require()
    data = json.loads(Path(a.file).read_text())
    if data.get("verdict") not in ("MATCH", "MISMATCH"):
        raise core.Usage("design review verdict must be MATCH or MISMATCH")
    if data.get("head") != r.head():
        raise core.Fail(f"design review covers {str(data.get('head'))[:12]}, HEAD is {r.head()[:12]}: re-review HEAD")
    (r.dir / "reports" / "design.json").write_text(json.dumps(data, indent=2))
    r.journal("found", f"design review {data['verdict']} ({len(data.get('diffs', []))} diffs)")
    print(f"DESIGN {data['verdict']}")
    return 0 if data["verdict"] == "MATCH" else 1


# ---------------------------------------------------------------- PR media (screenshots on a media branch)

def _word_list(raw) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = [raw]
    return [str(word).strip() for word in raw if str(word).strip()]


def approval_words(cfg: dict) -> list[str]:
    """Confirm, Approve, and `[ios] approve_words`. A tap on these needs a tx arming."""
    words, seen = [], set()
    for word in ["confirm", "approve", *_word_list((cfg.get("ios") or {}).get("approve_words"))]:
        key = word.casefold()
        if key not in seen:
            seen.add(key)
            words.append(word)
    return words


def secret_screen_words(cfg: dict) -> list[str]:
    """Built-in secret-screen words, then `[ios] secret_words`. Order is the refusal order."""
    words, seen = [], set()
    for word in [*DEFAULT_SECRET_WORDS, *_word_list((cfg.get("ios") or {}).get("secret_words"))]:
        key = word.casefold()
        if key not in seen:
            seen.add(key)
            words.append(word)
    return words


def word_in_labels(word: str, labels: list) -> bool:
    """True when a snapshot label shows this word, not as part of a longer token.

    "seed" does not match "seedling", and "private key" does not match "private keychain".
    A phrase still matches inside a sentence ("your private key is").
    """
    text = "\n".join(str(label) for label in labels)
    return re.search(rf"(?<![0-9A-Za-z]){re.escape(word)}(?![0-9A-Za-z])", text, re.IGNORECASE) is not None


def matching_word(words: list[str], labels: list) -> str | None:
    for word in words:
        if word_in_labels(word, labels):
            return word
    return None


def _labels_path(main: Path, ticket: str) -> Path:
    return main / "task" / ticket / "verify" / "ui-labels.json"


def _captures_path(main: Path, ticket: str) -> Path:
    return main / "task" / ticket / "verify" / "captures.json"


def write_snapshot_labels(main: Path, ticket: str, labels: list[str]) -> None:
    path = _labels_path(main, ticket)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(list(labels)))


def read_snapshot_labels(main: Path, ticket: str) -> list[str] | None:
    """Labels from the latest UI snapshot, or None when this run has not snapshotted yet."""
    path = _labels_path(main, ticket)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError:
        return None
    if not isinstance(data, list):
        return None
    return [str(label) for label in data]


def record_capture(main: Path, ticket: str, image: Path, labels: list[str]) -> None:
    """Remember one simulator screenshot and the labels of the snapshot it was taken with."""
    path = _captures_path(main, ticket)
    path.parent.mkdir(parents=True, exist_ok=True)
    entries = []
    if path.is_file():
        try:
            loaded = json.loads(path.read_text())
        except json.JSONDecodeError:
            loaded = []
        if isinstance(loaded, list):
            entries = [entry for entry in loaded if isinstance(entry, dict)]
    key = str(image.resolve())
    entries = [entry for entry in entries if entry.get("path") != key]
    entries.append({"path": key, "labels": list(labels)})
    path.write_text(json.dumps(entries))


def capture_for(main: Path, ticket: str, image: Path) -> dict | None:
    path = _captures_path(main, ticket)
    if not path.is_file():
        return None
    try:
        entries = json.loads(path.read_text())
    except json.JSONDecodeError:
        return None
    if not isinstance(entries, list):
        return None
    key = str(image.resolve())
    for entry in reversed(entries):
        if isinstance(entry, dict) and entry.get("path") == key and isinstance(entry.get("labels"), list):
            return entry
    return None


TEXT_ENTRY_TYPES = {"TextField", "SecureTextField", "TextArea", "SearchField", "TextView"}
TYPING_DRIVER_MISSING = (
    "typing driver missing: install AXe and put `axe` on PATH "
    "(https://github.com/cameroncooke/AXe) so `harness ios type` can read the accessibility tree"
)


def axe_argv() -> list[str]:
    """The typing driver. ``HARNESS_AXE`` replaces ``axe``, the way ``HARNESS_SIMCTL`` replaces simctl.

    AXe types from stdin, so the seed never sits on the command line. ``idb ui text`` would.
    """
    return shlex.split(os.environ.get("HARNESS_AXE", "axe"))


def typing_driver_problem() -> str:
    try:
        argv = axe_argv()
    except ValueError:
        return "HARNESS_AXE is not a valid command"
    if argv and (Path(argv[0]).is_file() or shutil.which(argv[0])):
        return ""
    return TYPING_DRIVER_MISSING


def read_env_value(path: Path, name: str) -> str:
    """The value of ``name`` in an env file. Matching quotes are stripped. Nothing is expanded."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise core.Usage(f"--text-env must be a variable name, got {name}")
    if not path.is_file():
        raise core.Usage("no env file")
    try:
        text = path.read_text()
    except OSError:
        raise core.Usage("cannot read the env file") from None
    found = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() != name:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        found = value
    if found is None:
        raise core.Fail(f"{name} is not set in the env file")
    if found == "":
        raise core.Fail(f"{name} is empty in the env file")
    return found


def flatten_elements(data) -> list[dict]:
    """Elements of an AXe accessibility tree, parents before their children."""
    found: list[dict] = []

    def walk(node) -> None:
        if isinstance(node, dict):
            found.append(node)
            kids = node.get("children")
            if isinstance(kids, list):
                for kid in kids:
                    walk(kid)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(data)
    return found


def _blob(el: dict, *keys: str) -> str:
    return " ".join(str(el.get(key) or "") for key in keys).lower()


def is_text_entry(el: dict) -> bool:
    if str(el.get("type") or "") in TEXT_ENTRY_TYPES:
        return True
    blob = _blob(el, "role", "role_description", "subrole")
    return any(phrase in blob for phrase in ("text field", "text area", "search field", "text view"))


def _role_tokens(el: dict) -> list[str]:
    return re.findall(r"[a-z0-9]+", _blob(el, "type", "role", "role_description", "subrole"))


def is_masked(el: dict) -> bool:
    """AXe reports a masked field as type ``SecureTextField``. A secure role counts too.

    ``insecure`` is not masked: the word has to stand alone, or the role token has to be
    the secure-text-field type.
    """
    tokens = _role_tokens(el)
    if "secure" in tokens:
        return True
    return any(token in ("securetextfield", "axsecuretextfield") for token in tokens)


def is_focused(el: dict) -> bool:
    return any(el.get(key) in (True, "true", "True", 1, "1") for key in ("focused", "AXFocused", "hasFocus"))


def field_problem(elements: list[dict], secret: str) -> str | None:
    """Why this tree is not a masked field we can type into, or None.

    AXe's describe-ui JSON has no focus bit (and requesting traits returns an empty tree on
    Xcode 27). A single text field is the one in focus. A text view counts as a text field.
    When a dump does report focus, that element is where the keystrokes land, even when it
    is not a text field, and it must read as masked. A value that contains the secret is not.
    """
    fields = [el for el in elements if is_text_entry(el)]
    focused = [el for el in elements if is_focused(el)]
    if len(focused) > 1:
        return "more than one element is focused, so the text could land in either"
    if len(focused) == 1:
        field = focused[0]
    elif len(fields) == 1:
        field = fields[0]
    elif not fields:
        return "no text field is focused. Focus a masked field, then type."
    else:
        return "no field reports focus, and more than one text field is on screen. Focus the masked field, then type."
    if not is_text_entry(field) or not is_masked(field):
        return "the focused field is not masked. Refusing to type a secret into a visible field."
    shown = field.get("AXValue")
    if shown is None:
        shown = field.get("value")
    if secret and secret in str(shown or ""):
        return "the focused field shows its contents, so it is not masked. Refusing to type."
    return None


def _run_axe(args: list[str], stdin: str | None):
    try:
        return subprocess.run([*axe_argv(), *args], input=stdin, capture_output=True, text=True)
    except FileNotFoundError:
        raise core.Fail(TYPING_DRIVER_MISSING) from None


def _otp_code(stdout: str) -> str:
    """The one-time code is the first line only. Whitespace around that line is not part of it.

    A blank first line is empty even when a later line has text. That text is not typed.
    """
    if not stdout:
        return ""
    return stdout.splitlines()[0].strip()


def _fetch_otp(cmd: str, cwd: Path) -> tuple[str | None, int]:
    """Run ``otp_cmd`` once, and once more when it fails or prints no code.

    Only a successful code is returned. Stdout and stderr are otherwise discarded,
    so a failing inbox command cannot put the code into a message.
    """
    last = 1
    for _ in range(2):
        try:
            proc = subprocess.run(cmd, shell=True, cwd=str(cwd), capture_output=True,
                                  text=True, encoding="utf-8", errors="replace",
                                  stdin=subprocess.DEVNULL)
        except OSError:
            last = 1
            continue
        # Some shells exec a lone command, so a kill arrives as -signal. Report it as 128+signal.
        last = proc.returncode if proc.returncode >= 0 else 128 - proc.returncode
        if last == 0:
            code = _otp_code(proc.stdout)
            if code:
                return code, 0
    return None, last


def _accessibility_tree(udid: str):
    described = _run_axe(["describe-ui", "--udid", udid], None)
    if described.returncode != 0:
        raise core.Fail(f"cannot read the accessibility tree (axe describe-ui exit {described.returncode})")
    try:
        return json.loads(described.stdout)
    except json.JSONDecodeError:
        raise core.Fail("the accessibility dump is not JSON") from None


def _type_into_field(udid: str, secret: str, tree, r) -> int:
    why = field_problem(flatten_elements(tree), secret)
    if why:
        raise core.Fail(why)
    typed = _run_axe(["type", "--stdin", "--udid", udid], secret)
    if typed.returncode != 0:
        raise core.Fail(f"typing failed (axe type exit {typed.returncode})")
    line = f"typed {len(secret)} characters"
    log = r.dir / "logs" / "type.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a") as f:
        f.write(line + "\n")
    r.journal("decided", line)
    print(line)
    return 0


def cmd_type(a) -> int:
    """Type a seed or one-time code into the focused masked field. Print only its length."""
    r = core.Run(a.key).require()
    problem = typing_driver_problem()
    if problem:
        raise core.Fail(problem)
    udid = str(r.state().get("sim_udid") or "").strip()
    if not udid:
        raise core.Fail("no simulator claimed: `harness ios sim claim <T>` first")
    if a.otp and (a.text_env or a.env_file):
        raise core.Usage("--otp does not take --text-env or --env-file")
    tree = _accessibility_tree(udid)
    if a.otp:
        cmd = str(ios_cfg(r.config).get("otp_cmd") or "").strip()
        if not cmd:
            raise core.Usage("set [ios] otp_cmd in .harness/config.toml to the command that prints a one-time code")
        # Refuse an obvious wrong field before fetching, so a one-time code is not spent.
        why = field_problem(flatten_elements(tree), "")
        if why:
            raise core.Fail(why)
        secret, status = _fetch_otp(cmd, r.root)
        if not secret:
            if status == 0:
                print("FAIL otp_cmd produced no code")
                return 1
            shown = status if 0 < status <= 255 else 1
            print(f"FAIL otp_cmd failed (exit {shown})")
            return shown
    else:
        if not a.text_env or not a.env_file:
            raise core.Usage("type needs --text-env and --env-file, or --otp")
        secret = read_env_value(Path(a.env_file), a.text_env)
    return _type_into_field(udid, secret, tree, r)


def github_slug(url: str) -> str:
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$", url.strip())
    return m.group(1) if m else ""


def cmd_media(a) -> int:
    """Commit screenshots to `harness-media/<t>` (never the PR branch) and print image markdown for the PR body.

    A file must already be in the run's capture log, recorded with the UI snapshot that was on screen.
    A snapshot label that matches a secret word refuses the push. A dev-menu word is printed and still pushed.
    """
    r = core.Run(a.key).require()
    flags = []
    for f in a.files:
        p = Path(f)
        if not p.is_file() or p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".gif", ".mp4", ".mov"):
            raise core.Usage(f"{f}: only existing image or video files")
        entry = capture_for(r.main, r.key, p)
        if entry is None:
            raise core.Fail(f"{p.name} is not in the capture log: take snapshot_ui, then a simulator screenshot, and pass that file")
        labels = entry["labels"]
        word = matching_word(secret_screen_words(r.config), labels)
        if word:
            raise core.Fail(f"{p.name} is a secret screen: its snapshot matches '{word}'")
        dev = matching_word(DEV_MENU_WORDS, labels)
        if dev:
            flags.append(f"FLAG dev-menu: {p.name} matches '{dev}'")
    remote = r.config["repo"]["remote"]
    ref = f"refs/heads/harness-media/{r.key.lower()}"
    env = {**os.environ, "GIT_INDEX_FILE": str(r.dir / "media.index")}

    def g(*args, stdin=None):
        p = core.git_run(r.main, *args, env=env, input=stdin)
        if p.returncode:
            raise core.Usage(f"git {' '.join(args)} failed: {p.stderr.strip()}")
        return p.stdout.strip()

    core.git_run(r.main, "fetch", "--quiet", remote, f"{ref}:{ref}")
    parent = core.git_run(r.main, "rev-parse", "--verify", "--quiet", ref).stdout.strip()
    (r.dir / "media.index").unlink(missing_ok=True)
    if parent:
        g("read-tree", parent)
    names = []
    for f in a.files:
        p = Path(f)
        blob = g("hash-object", "-w", str(p))
        name = f"{r.key}/{p.name}"
        g("update-index", "--add", "--cacheinfo", f"100644,{blob},{name}")
        names.append(name)
    tree = g("write-tree")
    commit = g("commit-tree", tree, *(["-p", parent] if parent else []), "-m", f"{r.key} PR media")
    g("update-ref", ref, commit)
    push = core.git_run(r.main, "push", "--quiet", remote, f"{commit}:{ref}")
    if push.returncode:
        raise core.Usage(f"pushing media failed: {push.stderr.strip()}")
    slug = github_slug(core.git_run(r.main, "remote", "get-url", remote).stdout)
    for flag in flags:
        print(flag)
    for name in names:
        url = f"https://github.com/{slug}/blob/{commit}/{name}?raw=true" if slug else f"{ref}:{name}"
        print(f"![{Path(name).stem}]({url})")
    return 0


# ---------------------------------------------------------------- core hooks

def ui_changed(r, head: str = "HEAD") -> list[str]:
    files = core.git(r.root if head == "HEAD" else r.main, "diff", "--name-only",
                     f"{r.state()['base_sha']}..{head}").splitlines()
    globs = ios_cfg(r.config)["ui_globs"]
    return [f for f in files if any(fnmatch.fnmatch(f, g) or fnmatch.fnmatch(Path(f).name, g) for g in globs)]


def sim_gate(r) -> list[str]:
    conflict = claimed_sim_problem(r)
    return [conflict] if conflict else []


def has_design(text: str) -> bool:
    return core.sections(text).get("design", "").strip().lower() not in ("", "none", "n/a")


def design_problems(r, head: str) -> list[str]:
    p = r.dir / "reports" / "design.json"
    if not p.exists():
        return ["contract has ## Design: record a design review (`harness.py ios design`)"]
    d = json.loads(p.read_text())
    if d.get("head") != head:
        return ["design review does not cover HEAD"]
    return [] if d.get("verdict") == "MATCH" else [f"design review says {d.get('verdict')}"]


def design_gate(r) -> list[str]:
    return design_problems(r, r.head()) if has_design((r.contract() or {}).get("text") or "") else []


def design_attested(claimed, ev) -> list[str] | None:
    """The run's own record of its design review. Any contract that asks for one is enough, the run's copy included."""
    if not any(has_design(text) for text in (*ev.contracts, ev.claimed_contract)):
        return None
    return design_problems(claimed, ev.head)


def media_problems(body: str) -> list[str]:
    if re.search(r"!\[[^\]]*\]\(|<img\s", body):
        return []
    return ["UI files changed but the PR body has no screenshot (`harness.py ios media`)"]


def media_gate(r) -> list[str]:
    if ios_cfg(r.config)["pr_media"] == "off" or not ui_changed(r):
        return []
    return media_problems((core.pr_view(r) or {}).get("body", ""))


def media_again(c, ev) -> list[str] | None:
    if ios_cfg(c.config)["pr_media"] == "off" or not ui_changed(c, ev.head):
        return None
    return media_problems(ev.body)


def tx_gate(r) -> list[str]:
    return ["tx is still armed: `harness.py ios tx <T> disarm`"] if r.state().get("tx_armed") else []


GATES = (
    Gate("claimed simulator", sim_gate,
              stays="it is the simulator this run claimed on this machine; the Verifier's checks fail by themselves there"),
    Gate("design review", design_gate, attest=design_attested),
    Gate("UI screenshot", media_gate, again=media_again),
    Gate("tx disarmed", tx_gate,
              stays="an armed tx lets this run's session tap once and expires by itself; it says nothing about the PR"),
)


def check_method(r) -> str:
    """Adapter hook: the mock a `{mock_port}` check command calls, as a Proof method.

    `[ios] check_mock` names the scenario. With one pack on the base, it is that one.
    """
    named = ios_cfg(r.config)["check_mock"]
    if named:
        return f"mock:{named}"
    listed = core.git_run(r.main, "ls-tree", "-d", "--name-only", f"{r.state()['base_sha']}:.harness/mock")
    packs = listed.stdout.splitlines()
    if listed.returncode and (r.main / ".harness" / "mock").is_dir():  # a Team repo keeps its packs out of git
        packs = sorted(p.parent.name for p in (r.main / ".harness" / "mock").glob("*/routes.json"))
    if len(packs) != 1:
        raise core.Fail(f"it needs {{mock_port}}, and the base has {len(packs)} scenario packs: name one in "
                        "`[ios] check_mock`")
    return f"mock:{packs[0]}"


def cleanup(r) -> list[str]:
    return stop_mock(r) + release_sim(r)


def ui_driver_problem(main: Path) -> str:
    """'' when Claude Code has the UI driver for this repo, else what doctor prints."""
    claude = shutil.which(os.environ.get("HARNESS_CLAUDE", "claude"))
    if not claude:
        return "claude CLI not on PATH: cannot check the UI driver"
    try:  # `mcp get` starts the server to check it, so it can hang
        p = subprocess.run([claude, "mcp", "get", UI_DRIVER_NAME], capture_output=True, text=True,
                           cwd=main, timeout=60)
    except subprocess.TimeoutExpired:
        return "`claude mcp get` timed out: cannot check the UI driver"
    return "" if p.returncode == 0 else \
        f"UI driver missing: claude mcp add --scope local {UI_DRIVER_NAME} -- npx -y {UI_DRIVER} mcp"


def init_notes(r) -> list[str]:
    """Said at init, before planning, so the run can plan its proofs around a missing driver."""
    if not ui_driver_problem(r.main):
        return []
    return ["NOTICE no UI driver: simulator proof stops at launch-level evidence unless an XCUITest "
            "companion is used (`harness doctor` has the fix)"]


def doctor_checks(main: Path, cfg: dict) -> list:
    def xcode():
        if not shutil.which("xcodebuild"):
            return "xcodebuild not on PATH (install Xcode, then `xcode-select -s`)"
        p = subprocess.run(["xcodebuild", "-version"], capture_output=True, text=True)
        return "" if p.returncode == 0 else p.stderr.strip()[:200]

    def runtime():
        return pin_problem(cfg, main)

    def driver():
        return ui_driver_problem(main)

    def mock():
        args = ios_cfg(cfg)["mock_launch_args"]
        packs = list((main / ".harness" / "mock").glob("*/routes.json"))
        if packs and "{mock_port}" not in args:
            return "mock packs exist but [ios] mock_launch_args has no {mock_port} for the app to reach them"
        return ""

    def typing_driver():
        return typing_driver_problem()

    def count_regex():
        regex = str((cfg.get("commands") or {}).get("tests_ran_regex") or "")
        if not XCODE27_FIXTURE.is_file():
            return f"tests_ran_regex cannot be checked: bundled fixture {XCODE27_FIXTURE_NAME} is missing"
        if count_tests(regex, XCODE27_FIXTURE.read_text()) <= 0:
            return f"tests_ran_regex captures nothing from {XCODE27_FIXTURE_NAME}"
        return ""

    return [("xcode", xcode), ("simulator pin", runtime), (f"UI driver {UI_DRIVER}", driver),
            ("typing driver (axe)", typing_driver), ("mock launch args", mock),
            ("tests_ran_regex on the Xcode 27 fixture", count_regex)]


def register(sub) -> None:
    ios = sub.add_parser("ios", help="iOS adapter: simulator, mock backend, tx arming, design review, PR media, seed and OTP typing")
    isub = ios.add_subparsers(dest="ios_cmd", required=True)

    s = isub.add_parser("sim", help="claim (create + boot), release or show this run's own simulator")
    s.add_argument("action", choices=["claim", "release", "status"])
    s.add_argument("key")
    s.set_defaults(fn=cmd_sim)

    s = isub.add_parser("mock", help="start/stop the mock backend on a scenario pack, or print launch args")
    s.add_argument("action", choices=["start", "stop", "status", "args"])
    s.add_argument("key")
    s.add_argument("scenario", nargs="?")
    s.set_defaults(fn=cmd_mock)

    s = isub.add_parser("tx", help="arm one value-moving tap for a [tx] item on a test account, or disarm")
    s.add_argument("action", choices=["arm", "disarm"])
    s.add_argument("key")
    s.add_argument("item", nargs="?")
    s.add_argument("--account")
    s.set_defaults(fn=cmd_tx)

    s = isub.add_parser("design", help="record the design reviewer's verdict for HEAD")
    s.add_argument("key")
    s.add_argument("--file", required=True)
    s.set_defaults(fn=cmd_design)

    s = isub.add_parser("type", help="type a seed or one-time code into the focused masked field; prints only the length")
    s.add_argument("key")
    s.add_argument("--otp", action="store_true",
                   help="type the code printed by [ios] otp_cmd; the code is never printed")
    s.add_argument("--text-env", help="variable name in the env file; the value is never printed")
    s.add_argument("--env-file", help="env file to read the variable from")
    s.set_defaults(fn=cmd_type)

    s = isub.add_parser("media", help="push screenshots to a media branch and print PR image markdown")
    s.add_argument("key")
    s.add_argument("files", nargs="+")
    s.set_defaults(fn=cmd_media)


# ---------------------------------------------------------------- Bootstrap and doctor

MARKERS = ("*.xcodeproj", "*.xcworkspace", "Package.swift")


def markers(main: Path, files: list[str]) -> list[str]:
    """Adapter hook: the Xcode projects, workspaces and Swift packages among the tracked files."""
    return sorted({"/".join(f.split("/")[:i + 1]) for f in files for i, part in enumerate(f.split("/"))
                   if any(fnmatch.fnmatch(part, m) for m in MARKERS)})


def _boot_trial_simulator(cfg: dict, main: Path) -> str:
    """Create and boot a simulator from the pin. Its id."""
    problem = pin_problem(cfg, main)
    if problem:
        raise core.Fail(problem)
    try:
        runtime, devtype, _name = claimed_device(cfg, main)
    except RuntimeError as e:
        raise core.Fail(str(e))
    created = subprocess.run([*simctl(), "create", "harness-doctor", devtype, runtime],
                             capture_output=True, text=True)
    if created.returncode:
        detail = created.stderr.strip() or created.stdout.strip() or f"exit {created.returncode}"
        raise core.Fail(f"simulator for the pin could not be created: {detail}")
    lines = [line.strip() for line in created.stdout.splitlines() if line.strip()]
    udid = lines[-1] if lines else ""
    # The id is pasted into a shell command. A UUID cannot break out of it.
    if not re.fullmatch(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}", udid):
        if udid:
            subprocess.run([*simctl(), "delete", udid], capture_output=True)
        raise core.Fail("simulator for the pin could not be created: simctl create did not print a simulator id")
    booted = subprocess.run([*simctl(), "boot", udid], capture_output=True, text=True)
    if booted.returncode:
        subprocess.run([*simctl(), "delete", udid], capture_output=True)
        detail = booted.stderr.strip() or booted.stdout.strip() or f"exit {booted.returncode}"
        raise core.Fail(f"simulator {udid} did not boot: {detail}")
    return udid


@contextlib.contextmanager
def trial(cfg: dict, main: Path, commands: str):
    """Adapter hook: a simulator from the pin for doctor's round trip.

    Every iOS test command contains {sim}. Skipping it let a regex that counts nothing report PASS.
    """
    if "{sim}" not in commands:
        yield {}
        return
    udid = _boot_trial_simulator(cfg, main)
    try:
        yield {"{sim}": udid}
    finally:
        subprocess.run([*simctl(), "shutdown", udid], capture_output=True)
        subprocess.run([*simctl(), "delete", udid], capture_output=True)


ADAPTER = Adapter(
    name="ios",
    detect=detect,
    count_tests=count_tests,
    markers=markers,
    probe_suggestion=PROBE_SUGGESTION,
    doctor_checks=doctor_checks,
    trial=trial,
    ci_runner="macos-latest",
    excludes=(PIN_REL,),
    register=register,
    owned_keys=((("tx_*",), "harness ios tx arm|disarm <T>"),),
    slots=(Slot("{sim}", "sim_udid", "harness.py ios sim <T> claim", port=False),
           Slot("{mock_port}", "mock_port", "harness.py ios mock <T> start <scenario>")),
    init_notes=init_notes,
    cleanup=cleanup,
    fingerprint_extra=fingerprint_extra,
    failure_class=failure_class,
    selected_tests=selected_tests,
    test_notes=test_notes,
    claimed_sim_problem=claimed_sim_problem,
    gates=GATES,
    serves=serves,
    server=server,
    check_method=check_method,
)

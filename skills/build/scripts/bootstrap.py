"""Per-repo setup commands for harness.py: inspect, bootstrap, doctor, backup, restore.

Registered into harness.py's CLI by `register(sub, h)`, where `h` is the running harness module.
"""
from __future__ import annotations

import datetime as dt
import fnmatch
import hashlib
import importlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import plugin_freshness

_HOOK_LAUNCH = Path(__file__).resolve().parents[3] / "hooks" / "launch.py"


def _hook_launch():
    """Load hooks/launch.py (same resolver doctor and the launcher share)."""
    spec = importlib.util.spec_from_file_location("harness_hook_launch", _HOOK_LAUNCH)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod

MONEY_WORDS = r"(?i)\b(payment|wallet|transfer|withdraw|deposit|checkout|purchase|StoreKit|SKPayment|Stripe|balance|sign(ing)?Transaction)\b"
IOS_MARKERS = ("*.xcodeproj", "*.xcworkspace", "Package.swift")
GUIDES = ("CLAUDE.md", "AGENTS.md", "README.md", "CONTRIBUTING.md")
# Shell reads the settings rules can name. Checked against Claude Code's permission docs
# (https://code.claude.com/docs/en/permissions): Bash `*` matches any text, including spaces,
# so `Bash(cat *.env*)` denies `cat` when that pattern text appears. It does not match
# `/bin/cat`, `sh -c`, or a name held only in a variable. `Grep(path)` rules are accepted and
# never matched; `Read(path)` is what covers Grep and Glob. `.env.example` stays a guard
# exception: a later `Read(!.env.example)` in the same file can carve that name out of an
# earlier Read or Edit rule, but a Bash rule cannot, and the spec keeps the exception on the guard.
# `harness ios type --env-file <secret>` is not one of these verbs, so a generated
# Bash rule does not match it. A blanket `Bash(*pattern*)` would, and must not be added.
READ_VERBS = ("cat", "less", "head", "tail", "grep", "rg", "sed", "awk", "cp", "mv", "echo",
              "tee", "xxd", "strings", "source")
SECRET_VALUES = [
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "a PEM private key"),
    (r"\bAKIA[0-9A-Z]{16}\b", "an AWS access key"),
    (r"\b(sk|rk)_live_[0-9A-Za-z]{16,}", "a live API secret"),
    (r"\bxox[abprs]-[0-9A-Za-z-]{10,}", "a Slack token"),
    (r"hooks\.slack\.com/services/\S+", "a Slack webhook URL"),
    (r"\bgh[pousr]_[0-9A-Za-z]{30,}", "a GitHub token"),
    (r"(?i)\b\w*(secret|token|password|passwd|api_?key)\w*\s*[:=]\s*['\"]?[A-Za-z0-9/+_\-]{20,}", "a secret-named value"),
]
REVIEW_CHECKS_HEADER = """# Review checks

Learned, repo-local checks. Each is triggered by a diff shape and is at most two sentences.
A finding that cites one (`"check": "RC-n"`) is raised to at least P2. The retro adds and retires them.

"""


# ---------------------------------------------------------------- helpers

def toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(toml_value(x) for x in v) + "]"
    if isinstance(v, dict):
        if not v:
            return "{}"
        return "{ " + ", ".join(f"{json.dumps(str(k))} = {toml_value(x)}" for k, x in v.items()) + " }"
    return json.dumps(str(v))


def write_toml(path: Path, cfg: dict) -> None:
    out = ["# .harness/config.toml — written by /harness:harness-init; safe to edit by hand.", ""]
    for section, values in cfg.items():
        out.append(f"[{section}]")
        out += [f"{k} = {toml_value(v)}" for k, v in values.items()]
        out.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out))


def tracked_files(main: Path) -> list[str]:
    p = subprocess.run(["git", "-C", str(main), "ls-files"], capture_output=True, text=True)
    return p.stdout.splitlines()


def snapshot_sources(main: Path) -> list[Path]:
    """The repo's harness files that live outside git when the repo is a team repo.

    The simulator pin stays on this machine. A hub snapshot is committed and pushed,
    so copying it would hand another machine this one's device and runtime.
    """
    pin = main / ".harness" / "simulator-pin.json"
    doctor_log = (main / ".harness" / "doctor").resolve()
    files = [f for f in sorted((main / ".harness").rglob("*"))
             if f.is_file() and f != pin and doctor_log not in f.resolve().parents]
    for extra in (main / ".claude" / "settings.local.json",):
        if extra.exists():
            files.append(extra)
    return files


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def secret_patterns(builtin, extra) -> list[str]:
    """The one secret list: the guard's built-in globs, then `[secrets] patterns`."""
    if extra is None:
        extra = []
    elif isinstance(extra, str):
        extra = [extra]
    patterns: list[str] = []
    for raw in [*builtin, *extra]:
        pattern = str(raw).strip()
        if pattern and pattern not in patterns:
            patterns.append(pattern)
    return patterns


def bash_secret_rule(verb: str, pattern: str) -> str:
    """`Bash(cat *.env*)`. A pattern that already starts or ends with `*` is not doubled."""
    body = pattern if pattern.startswith("*") else f"*{pattern}"
    if not body.endswith("*"):
        body += "*"
    return f"Bash({verb} {body})"


def secret_deny_rules(patterns: list[str]) -> list[str]:
    """Read and Edit at the filename and at any depth, plus Bash rules for each read verb.

    Bare `Read(.env)` and `Read(**/.env)` match the same files in current Claude Code;
    both are written so a settings file still shows the any-depth form. Patterns that wrap
    to the same Bash rule (`*.pem` and `*.pem*`) are written once.
    """
    rules = []
    seen: set[str] = set()
    for pattern in patterns:
        batch = [f"Read({pattern})", f"Read(**/{pattern})", f"Edit({pattern})", f"Edit(**/{pattern})"]
        batch += [bash_secret_rule(verb, pattern) for verb in READ_VERBS]
        for rule in batch:
            if rule not in seen:
                seen.add(rule)
                rules.append(rule)
    return rules


def generated_deny_path(main: Path) -> Path:
    return main / ".harness" / "secret-deny.json"


class DenyManifestError(Exception):
    """`.harness/secret-deny.json` exists but cannot be used to tell generated rules from owner rules."""


def load_generated_deny(main: Path) -> list[str]:
    path = generated_deny_path(main)
    if not path.exists():
        return []
    rel = path.relative_to(main)
    try:
        text = path.read_text()
    except OSError as e:
        raise DenyManifestError(f"{rel} cannot be read ({e})") from e
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise DenyManifestError(f"{rel} is not valid JSON ({e})") from e
    rules = data.get("rules") if isinstance(data, dict) else None
    if not isinstance(rules, list) or any(not isinstance(rule, str) for rule in rules):
        raise DenyManifestError(f"{rel} must be a JSON object with a string list 'rules'")
    return rules


def save_generated_deny(main: Path, rules: list[str]) -> None:
    path = generated_deny_path(main)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"rules": rules}, indent=2) + "\n")


def install_secret_deny(main: Path, settings: Path, patterns: list[str]) -> int:
    """Merge generated deny rules into `settings`. Returns how many rules were new.

    The manifest is written before settings. A crash between the two still lets the next
    run add rules that have not landed yet; the reverse would freeze them as owner rules.
    """
    generated = secret_deny_rules(patterns)
    data = json.loads(settings.read_text()) if settings.exists() else {}
    permissions = data.setdefault("permissions", {})
    deny = permissions.get("deny", [])
    if not isinstance(deny, list):
        raise DenyManifestError(f"{settings.relative_to(main)} permissions.deny is not a list")
    merged = merge_secret_deny(list(deny), generated, load_generated_deny(main))
    added = [rule for rule in merged if rule not in set(deny)]
    permissions["deny"] = merged
    save_generated_deny(main, generated)
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps(data, indent=2) + "\n")
    return len(added)


def merge_secret_deny(existing: list[str], generated: list[str], previous: list[str]) -> list[str]:
    """Keep owner rules. Drop generated rules that are no longer in the set, then add the rest."""
    generated_set = set(generated)
    previous_set = set(previous)
    kept = [rule for rule in existing if rule not in previous_set or rule in generated_set]
    have = set(kept)
    return kept + [rule for rule in generated if rule not in have]


# ---------------------------------------------------------------- inspect

def cmd_inspect(a, h) -> int:
    main = h.main_root()
    files = tracked_files(main)
    generic = importlib.import_module("adapters.generic")
    found = generic.detect(main)
    ios = sorted({"/".join(f.split("/")[:i + 1]) for f in files for i, part in enumerate(f.split("/"))
                  if any(fnmatch.fnmatch(part, m) for m in IOS_MARKERS)})
    api_markers = importlib.import_module("adapters.api").api_markers(main)
    authors = subprocess.run(["git", "-C", str(main), "shortlog", "-sne", "HEAD"], capture_output=True, text=True)
    remote = subprocess.run(["git", "-C", str(main), "remote", "get-url", "origin"], capture_output=True, text=True)
    head_ref = subprocess.run(["git", "-C", str(main), "symbolic-ref", "--short", "refs/remotes/origin/HEAD"],
                              capture_output=True, text=True)
    base = head_ref.stdout.strip().split("/", 1)[-1] if head_ref.returncode == 0 else \
        subprocess.run(["git", "-C", str(main), "branch", "--show-current"], capture_output=True, text=True).stdout.strip()
    money = []
    for f in files:
        if Path(f).suffix in {".swift", ".ts", ".tsx", ".js", ".py", ".go", ".rs", ".kt", ".java"}:
            try:
                if re.search(MONEY_WORDS, (main / f).read_text(errors="ignore")):
                    money.append(f)
            except OSError:
                pass
    secrets = [f for f in os.listdir(main) if h.is_secret(f)]
    facts = {
        "main": str(main), "base": base or "main", "remote": remote.stdout.strip(),
        "authors": len([l for l in authors.stdout.splitlines() if l.strip()]),
        "detected": found, "ios_markers": ios, "api_markers": api_markers,
        "money_files": money[:15], "money_count": len(money),
        "guides": [g for g in GUIDES if (main / g).exists()],
        "ci": [f for f in files if f.startswith(".github/workflows/")],
        "untracked_secret_files": secrets,
        "docs_watch": h.docs_pass.suggest(files),
        "has_config": (main / ".harness" / "config.toml").exists(),
    }
    print(json.dumps(facts, indent=2))
    return 0


# ---------------------------------------------------------------- bootstrap

def cmd_bootstrap(a, h) -> int:
    main = h.main_root()
    cfg = h.load_config(main)
    cfg["repo"]["policy"] = a.policy
    if a.base:
        cfg["repo"]["base"] = a.base
    cfg["adapter"]["name"] = a.adapter
    cfg.setdefault("app", {})["moves_value"] = a.money == "yes"  # turns on the iOS tap guard
    try:
        ad = importlib.import_module(f"adapters.{a.adapter}")
    except ModuleNotFoundError:
        ad = None
    if a.copy is not None:
        copy = list(a.copy)
    else:
        copy = list(cfg.get("worktree", {}).get("copy", []))
        # Adapter may wire stack-specific defaults (e.g. API secrets → worktree.copy).
        if not copy and ad:
            wire = getattr(ad, "bootstrap_worktree_copy", None)
            if wire:
                wired = list(wire(main, h) or [])
                if wired:
                    copy = wired
                    print(f"WIRED worktree.copy from secret files: {', '.join(copy)}")
    cfg.setdefault("worktree", {})["copy"] = copy
    seal = getattr(ad, "seal_secret_excludes", None) if ad else None
    if seal:
        seal(main, h)
    for kv in a.set or []:
        if "=" not in kv or "." not in kv.split("=", 1)[0]:
            raise h.Usage(f"--set expects section.key=value, got {kv}")
        key, value = kv.split("=", 1)
        section, name = key.split(".", 1)
        if section == "docs":
            if not name.startswith("watch."):
                raise h.Usage(f"--set expects docs.watch.<glob>=<doc path>, got {kv}")
            rules = cfg.setdefault("docs", {}).setdefault("watch", {})
            if value.strip():
                rules[name[len("watch."):]] = value
            else:  # an empty value removes the rule
                rules.pop(name[len("watch."):], None)
            continue
        if section == "probes":
            if not value.strip():  # an empty value removes the probe
                cfg.get("probes", {}).pop(name, None)
                continue
            check_probe(h, name, value)
        cfg.setdefault(section, {})[name] = value
    write_toml(main / ".harness" / "config.toml", cfg)
    print(f"WROTE .harness/config.toml (policy {a.policy}, adapter {a.adapter})")

    checks = main / ".harness" / "review-checks.md"
    if not checks.exists():
        checks.write_text(REVIEW_CHECKS_HEADER)
        print("WROTE .harness/review-checks.md")

    h.ensure_excludes(main)
    if a.policy == "team":
        add_exclude(h, main, ".harness/")
        print("EXCLUDED .harness/ via .git/info/exclude (team repo: harness files stay local; back them up)")

    settings = main / ".claude" / ("settings.local.json" if a.policy == "team" else "settings.json")
    patterns = secret_patterns(h.SECRET_GLOBS, cfg.get("secrets", {}).get("patterns"))
    try:
        added = install_secret_deny(main, settings, patterns)
    except DenyManifestError as e:
        raise h.Fail(str(e)) from e
    print(f"MERGED {added} secret deny rule(s) into {settings.relative_to(main)}")
    return 0


def check_probe(h, name: str, command: str) -> None:
    """Refuse a Probe that `harness probe` would refuse on every call."""
    if not re.fullmatch(r"[\w-]+", name):
        raise h.Usage(f"probe name `{name}`: letters, digits, `_` and `-` only")
    try:
        words = shlex.split(command)
    except ValueError as e:
        raise h.Usage(f"probes.{name}: {e}") from e
    if not any("{query}" in word for word in words):
        raise h.Usage(f"probes.{name} has no {{query}} slot")


INTERPRETERS = re.compile(r"(?:python[\d.]*|sh|bash|zsh|node|ruby|perl)$")


def probe_problem(main: Path, command: str) -> str:
    """Why this Probe's program or script cannot run from the main checkout, or ''."""
    words = shlex.split(command)
    if not any("{query}" in word for word in words):
        return "no {query} slot"
    program = words[0]
    if "/" in program:
        path = main / program
        if not path.is_file():
            return f"script {program} is missing"
        if not os.access(path, os.X_OK):
            return f"script {program} is not executable"
    elif not shutil.which(program):
        return f"`{program}` is not on PATH"
    name = Path(program).name
    if INTERPRETERS.match(name):
        # After these the next word is code or a module, not a file. For a shell, -e is only an option.
        inline = ("-c",) if name.endswith("sh") else ("-c", "-m", "-e")
        for word in words[1:]:
            if word in inline:
                break
            if not word.startswith("-"):
                if "{query}" not in word and not (main / word).is_file():
                    return f"script {word} is missing"
                break
    return ""


def add_exclude(h, main: Path, entry: str) -> None:
    exclude = Path(h.git(main, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
    lines = exclude.read_text().splitlines() if exclude.exists() else []
    if entry not in lines:
        with exclude.open("a") as f:
            f.write(f"{entry}\n")


def _adapter_count(cfg: dict):
    """The adapter's own counter. iOS summary-or-case counting is not the generic one."""
    name = str((cfg.get("adapter") or {}).get("name") or "generic")
    try:
        ad = importlib.import_module(f"adapters.{name}")
    except ModuleNotFoundError:
        ad = importlib.import_module("adapters.generic")
    counter = getattr(ad, "count_tests", None)
    if callable(counter):
        return counter
    return importlib.import_module("adapters.generic").count_tests


def _doctor_simulator(cfg: dict, main: Path) -> tuple[str, str]:
    """Create and boot a simulator from the pin. Returns (udid, error)."""
    ios = importlib.import_module("adapters.ios")
    problem = ios.pin_problem(cfg, main)
    if problem:
        return "", problem
    try:
        runtime, devtype, _name = ios.claimed_device(cfg, main)
    except RuntimeError as e:
        return "", str(e)
    created = subprocess.run([*ios.simctl(), "create", "harness-doctor", devtype, runtime],
                             capture_output=True, text=True)
    if created.returncode:
        detail = created.stderr.strip() or created.stdout.strip() or f"exit {created.returncode}"
        return "", f"simulator for the pin could not be created: {detail}"
    lines = [line.strip() for line in created.stdout.splitlines() if line.strip()]
    udid = lines[-1] if lines else ""
    # The id is pasted into a shell command. A UUID cannot break out of it.
    if not re.fullmatch(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}", udid):
        if udid:
            subprocess.run([*ios.simctl(), "delete", udid], capture_output=True)
        return "", "simulator for the pin could not be created: simctl create did not print a simulator id"
    booted = subprocess.run([*ios.simctl(), "boot", udid], capture_output=True, text=True)
    if booted.returncode:
        subprocess.run([*ios.simctl(), "delete", udid], capture_output=True)
        detail = booted.stderr.strip() or booted.stdout.strip() or f"exit {booted.returncode}"
        return "", f"simulator {udid} did not boot: {detail}"
    return udid, ""


def _release_doctor_simulator(udid: str) -> None:
    if not udid:
        return
    ios = importlib.import_module("adapters.ios")
    subprocess.run([*ios.simctl(), "shutdown", udid], capture_output=True)
    subprocess.run([*ios.simctl(), "delete", udid], capture_output=True)


# ---------------------------------------------------------------- doctor

def cmd_doctor(a, h) -> int:
    results: list[tuple[str, str]] = []

    def check(name, fn):
        try:
            problem = fn()
        except Exception as e:  # doctor reports, never crashes
            problem = str(e)
        results.append((name, problem or ""))

    main = h.main_root()
    cfg = h.load_config(main)

    def single_root():
        top = h.git(Path.cwd(), "rev-parse", "--show-toplevel")
        return "" if Path(top).resolve() == main.resolve() else f"run from the main checkout, not {top}"

    def python():
        return "" if sys.version_info >= (3, 11) else f"python {sys.version.split()[0]} < 3.11"

    hooks_py = None

    def hooks_interpreter():
        nonlocal hooks_py
        launch = _hook_launch()
        path = launch.resolve()
        if not path:
            return launch.INSTALL_MSG
        hooks_py = path
        return ""

    def config():
        if not (main / ".harness" / "config.toml").exists():
            return "no .harness/config.toml (run /harness:harness-init)"
        if cfg["adapter"]["name"] != "generic":
            try:
                importlib.import_module(f"adapters.{cfg['adapter']['name']}")
            except ModuleNotFoundError:
                return f"adapter {cfg['adapter']['name']} is not installed (falls back to generic)"
        return "" if (cfg["commands"].get("test") or "").strip() else "no [commands] test configured"

    def base():
        remote, b = cfg["repo"]["remote"], cfg["repo"]["base"]
        if subprocess.run(["git", "-C", str(main), "remote", "get-url", remote], capture_output=True).returncode:
            return f"no remote {remote}"
        p = subprocess.run(["git", "-C", str(main), "ls-remote", "--exit-code", "--heads", remote, b],
                           capture_output=True, text=True)
        return "" if p.returncode == 0 else f"base branch {b} not found on {remote}"

    def gh_auth():
        p = h.gh("auth", "status", cwd=main)
        return "" if p.returncode == 0 else "gh is not authenticated (`gh auth login`)"

    def tools():
        missing = []
        for name in ("setup", "typecheck", "lint", "test"):
            cmd = (cfg["commands"].get(name) or "").strip()
            words = [w for w in cmd.split() if "=" not in w]
            if words and not shutil.which(words[0]):
                missing.append(f"{name}: `{words[0]}` not on PATH")
        return "; ".join(missing)

    def excludes():
        exclude = Path(h.git(main, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
        lines = exclude.read_text().splitlines() if exclude.exists() else []
        want = list(h.EXCLUDES) + ([".harness/"] if cfg["repo"].get("policy") == "team" else [])
        miss = [w for w in want if w not in lines]
        return f"missing from .git/info/exclude: {', '.join(miss)}" if miss else ""

    def deny():
        rules = []
        for name in ("settings.json", "settings.local.json"):
            p = main / ".claude" / name
            if p.exists():
                rules += json.loads(p.read_text()).get("permissions", {}).get("deny", [])
        want = secret_deny_rules(secret_patterns(h.SECRET_GLOBS, cfg.get("secrets", {}).get("patterns")))
        miss = [d for d in want if d not in set(rules)]
        if not miss:
            return ""
        return f"{len(miss)} secret deny rule(s) missing, including {miss[0]} (re-run bootstrap)"

    def leaked():
        tracked = [f for f in tracked_files(main) if h.is_secret(f, cfg["secrets"].get("patterns", []))]
        return f"secret-looking files are tracked by git: {', '.join(tracked[:5])}" if tracked else ""

    def hub_remote():
        tasks = str(cfg.get("hub", {}).get("tasks_dir") or "").strip()
        if not tasks:
            return ""
        hub = hub_root(main, h)
        if hub is None:
            return "hub tasks_dir is set but no hub.toml was found; backups stay on this machine"
        if not h.git(hub, "remote", check=False).strip():
            return "hub has no remote; backups stay on this machine"
        return ""

    def probes():
        found = []
        for name, command in cfg["probes"].items():
            try:
                problem = probe_problem(main, str(command))
            except ValueError as e:
                problem = str(e)
            if problem:
                found.append(f"{name}: {problem}")
        return "; ".join(found)

    round_note = [""]

    def round_trip():
        if not a.full:
            return ""
        root = main / ".worktrees" / "_doctor"
        log = main / ".harness" / "doctor" / "round-trip.log"
        if root.exists():
            h.git(main, "worktree", "remove", "--force", str(root))
        test_cmd = str(cfg["commands"].get("test") or "")
        typecheck = str(cfg["commands"].get("typecheck") or "")
        udid = ""

        def open_worktree() -> list[str]:
            log.parent.mkdir(parents=True, exist_ok=True)
            start = f"{cfg['repo']['remote']}/{cfg['repo']['base']}"
            if subprocess.run(["git", "-C", str(main), "rev-parse", "--verify", "--quiet", start],
                              capture_output=True).returncode:
                start = cfg["repo"]["base"]
            h.git(main, "worktree", "add", "--quiet", "--detach", str(root), start)
            return h.prepare_worktree(main, cfg, root, log)

        try:
            # Every iOS test command contains {sim}, so skipping it let a regex
            # that counts nothing report PASS. The pin names the device to create.
            ios = str((cfg.get("adapter") or {}).get("name") or "") == "ios"
            if ios and ("{sim}" in test_cmd or "{sim}" in typecheck):
                udid, problem = _doctor_simulator(cfg, main)
                if problem:
                    return problem
                test_cmd = test_cmd.replace("{sim}", udid)
                typecheck = typecheck.replace("{sim}", udid)
            if "{sim}" in test_cmd or "{mock_port}" in test_cmd:
                notes = open_worktree()
                bad = [n for n in notes if n.startswith("WARN")]
                left = [token for token in ("{sim}", "{mock_port}") if token in test_cmd]
                bad.append(f"test command still contains {' and '.join(left)}; the round trip did not run")
                return "; ".join(bad)
            notes = open_worktree()
            bad = [n for n in notes if n.startswith("WARN")]
            # iOS tests are `xcodebuild test-without-building`. The count is only
            # real after typecheck, the same order `checks` and base_test_count use.
            build = typecheck.replace("{root}", str(root)).strip()
            if build:
                build_log = log.parent / "typecheck.log"
                built = h.run_command(build, root, build_log)
                if built.get("raw_exit"):
                    why = built.get("why") or f"exit {built['exit']}"
                    bad.append(f"typecheck failed on base ({why}) → {build_log}")
                    return "; ".join(bad)
            regex = str(cfg["commands"].get("tests_ran_regex") or "")
            res = h.run_command(test_cmd.replace("{root}", str(root)), root, log, regex, _adapter_count(cfg))
            text = log.read_text() if log.exists() else ""
            n = res.get("tests_ran")
            if res.get("raw_exit"):
                bad.append(f"test command failed on base ({res.get('why', 'exit ' + str(res['exit']))}) → {log}")
            elif n is not None and n < 0:
                bad.append("tests_ran_regex is empty: 0-tests-ran cannot be detected")
            elif n == 0 and regex and re.search(regex, text):
                bad.append(f"tests_ran_regex captured 0 tests → {log}")
            elif n == 0:
                bad.append(f"tests_ran_regex matched nothing → {log}")
            elif res["exit"]:
                bad.append(f"test command failed on base ({res.get('why', 'exit ' + str(res['exit']))}) → {log}")
            elif isinstance(n, int) and n > 0:
                round_note[0] = f" — {n} test" if n == 1 else f" — {n} tests"
            return "; ".join(bad)
        finally:
            _release_doctor_simulator(udid)
            if root.exists():
                h.git(main, "worktree", "remove", "--force", str(root), check=False)
                h.git(main, "worktree", "prune", check=False)

    def docs():
        remote, b = cfg["repo"]["remote"], cfg["repo"]["base"]
        for ref in (f"{remote}/{b}", b):
            p = subprocess.run(["git", "-C", str(main), "ls-tree", "-r", "--name-only", "-z", ref],
                               capture_output=True, text=True)
            if p.returncode == 0:
                return "; ".join(h.docs_pass.config_problems(cfg, [f for f in p.stdout.split("\0") if f]))
        return f"cannot list the files at {b}"

    check("main checkout (single root)", single_root)
    check("python ≥ 3.11", python)
    check("hooks interpreter", hooks_interpreter)
    check("config and adapter", config)
    check("base branch on remote", base)
    check("gh authenticated", gh_auth)
    check("command tools on PATH", tools)
    check("git excludes", excludes)
    check("secret deny rules", deny)
    check("no tracked secret files", leaked)
    if cfg.get("probes"):
        check("probe scripts", probes)
    if h.docs_pass.watch(cfg):
        check("docs watch rules", docs)
    check("worktree round trip: setup + tests on base" + ("" if a.full else " (skipped; --full)"), round_trip)
    hub_warn = hub_remote()
    try:
        ad = importlib.import_module(f"adapters.{cfg['adapter']['name']}")
    except ModuleNotFoundError:
        ad = None
    for name, fn in getattr(ad, "doctor_checks", lambda *_: [])(main, cfg, h):
        check(name, fn)

    failed = False
    for name, problem in results:
        detail = ""
        if name == "hooks interpreter" and not problem and hooks_py:
            detail = f" — {hooks_py}"
        if name.startswith("worktree round trip") and not problem and round_note[0]:
            detail = round_note[0]
        print(f"{'PASS' if not problem else 'FAIL'} {name}{'' if not problem else ' — ' + problem}{detail}")
        failed |= bool(problem)
    if hub_warn:
        print(f"WARN hub remote — {hub_warn}")
    try:
        plugin_detail = plugin_freshness.plugin_warning(plugin_freshness.plugin_root())
    except Exception as e:  # a stale-plugin warning never fails doctor
        plugin_detail = f"could not read plugin git state: {e}"
    if plugin_detail:
        print(f"WARN plugin — {plugin_detail}")
    print("DOCTOR FAIL" if failed else "DOCTOR OK")
    return 1 if failed else 0


# ---------------------------------------------------------------- backup and restore

def hub_root(main: Path, h) -> Path | None:
    """The hub that owns `[hub] tasks_dir`, or None when this repo has no hub."""
    raw = str((h.load_config(main).get("hub") or {}).get("tasks_dir") or "").strip()
    if not raw:
        return None
    start = Path(raw).expanduser()
    start = start.resolve() if start.is_absolute() else (main / start).resolve()
    for d in (start, *start.parents):
        if (d / "hub.toml").exists():
            return d
    return None


def backup_location(main: Path, dest: str | None, h) -> tuple[Path, Path | None]:
    """Snapshot directory, and the hub to commit into. `--dest` stays a plain folder."""
    if dest:
        return Path(dest).expanduser(), None
    hub = hub_root(main, h)
    if hub is not None:
        return hub / "backups" / main.name, hub
    return Path.home() / ".harness" / "backups" / main.name, None


def _hub_ignores_backups(hub: Path, h) -> None:
    check = h.run(["git", "-C", str(hub), "check-ignore", "-q", "--", "backups"])
    if check.returncode == 0:
        raise h.Fail("refused: the hub gitignore ignores backups/; snapshots must be committed")
    if check.returncode != 1:
        raise h.Fail(f"cannot tell whether the hub ignores backups/: {check.stderr.strip() or check.stdout.strip()}")


def _unstage_snapshot(hub: Path, rel: str, h) -> None:
    """Unstage one snapshot path. Other staged files and dirty tracked files stay."""
    if h.run(["git", "-C", str(hub), "rev-parse", "-q", "--verify", "HEAD"]).returncode == 0:
        h.run(["git", "-C", str(hub), "reset", "-q", "--", rel])
    else:
        h.run(["git", "-C", str(hub), "rm", "-r", "--cached", "-q", "--ignore-unmatch", "--", rel])


def _rollback_hub_commit(hub: Path, snap: Path, h) -> None:
    """Drop the snapshot commit without touching unrelated hub work."""
    rel = snap.relative_to(hub).as_posix()
    parent = h.run(["git", "-C", str(hub), "rev-parse", "-q", "--verify", "HEAD~1"])
    if parent.returncode == 0:
        h.git(hub, "reset", "-q", "--soft", "HEAD~1")
    else:
        h.git(hub, "update-ref", "-d", "HEAD")
    _unstage_snapshot(hub, rel, h)
    if snap.exists():
        shutil.rmtree(snap)


def _push_hub(hub: Path, h, *, fresh: bool) -> str:
    """Push HEAD. Returns 'unpushed', 'pushed', or 'uptodate'. Does not roll back."""
    remotes = [name for name in h.git(hub, "remote", check=False).split() if name]
    if not remotes:
        return "unpushed"
    remote = "origin" if "origin" in remotes else remotes[0]
    pushed = h.run(["git", "-C", str(hub), "push", remote, "HEAD"])
    if pushed.returncode != 0:
        detail = pushed.stderr.strip() or pushed.stdout.strip()
        if fresh:
            raise h.Fail(f"snapshot committed but push to {remote} failed: {detail}")
        raise h.Fail(f"existing snapshot could not be pushed to {remote}: {detail}")
    if "up-to-date" in (pushed.stderr + pushed.stdout):
        return "uptodate"
    print(f"PUSHED {remote}")
    return "pushed"


def _publish_snapshot(hub: Path, snap: Path, repo: str, h) -> None:
    rel = snap.relative_to(hub).as_posix()
    # -f: a hub ignore such as __pycache__/ or *.local.json must not drop a file the manifest lists.
    h.git(hub, "add", "-f", "--", rel)
    staged = set(h.git(hub, "diff", "--cached", "--name-only", "--", rel).splitlines())
    missing = [p.relative_to(hub).as_posix() for p in sorted(snap.rglob("*"))
               if p.is_file() and p.relative_to(hub).as_posix() not in staged]
    if missing:
        _unstage_snapshot(hub, rel, h)
        raise h.Fail(f"refused: {missing[0]} was not staged for the hub commit")
    h.git(hub, "commit", "-q", "-m", f"backup {repo} {snap.name}", "--", rel)
    try:
        state = _push_hub(hub, h, fresh=True)
    except (h.Fail, h.Usage):
        _rollback_hub_commit(hub, snap, h)
        raise
    if state == "unpushed":
        print("NOT PUSHED hub has no remote")


def take_snapshot(h, dest: str | None = None) -> int:
    main = h.main_root()
    files = snapshot_sources(main)
    exclude = Path(h.git(main, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
    pairs = [(f, f.relative_to(main)) for f in files]
    if exclude.exists():
        pairs.append((exclude, Path("git-info-exclude")))
    extra = h.load_config(main)["secrets"].get("patterns", [])
    for src, rel in pairs:
        if h.is_secret(str(rel), extra) or rel.suffix == ".log":
            raise h.Fail(f"refused: {rel} looks like a secret or log file")
        text = src.read_text(errors="ignore")
        for pattern, what in SECRET_VALUES:
            if re.search(pattern, text):
                raise h.Fail(f"refused: {rel} contains what looks like {what}; remove it and retry")
    manifest = "".join(f"{sha(src)}  {rel}\n" for src, rel in pairs)
    folder, hub = backup_location(main, dest, h)
    snaps = sorted(p for p in folder.glob("*") if (p / "MANIFEST.sha256").exists()) if folder.exists() else []
    if snaps and (snaps[-1] / "MANIFEST.sha256").read_text() == manifest:
        if hub is not None:
            _push_hub(hub, h, fresh=False)  # a remote added after the last snapshot still receives it
        print(f"SKIP unchanged since {snaps[-1].name}")
        return 0
    if hub is not None:
        _hub_ignores_backups(hub, h)
    stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    snap = folder / stamp
    n = 2
    while snap.exists():
        snap = folder / f"{stamp}-{n}"
        n += 1
    for src, rel in pairs:
        (snap / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, snap / rel)
    (snap / "MANIFEST.sha256").write_text(manifest)
    if hub is not None:
        try:
            _publish_snapshot(hub, snap, main.name, h)
        except (h.Fail, h.Usage):
            # A failed commit leaves the copy untracked; a failed push already rolled the commit back.
            rel = snap.relative_to(hub).as_posix()
            _unstage_snapshot(hub, rel, h)
            if snap.exists():
                shutil.rmtree(snap)
            raise
    print(f"BACKED UP {len(pairs)} file(s) → {snap}")
    return 0


def cmd_backup(a, h) -> int:
    return take_snapshot(h, a.dest)


def cmd_restore(a, h) -> int:
    main = h.main_root()
    dest = backup_location(main, a.dest, h)[0]
    snaps = sorted(p for p in dest.glob("*") if (p / "MANIFEST.sha256").exists()) if dest.exists() else []
    if not snaps:
        raise h.Usage(f"no snapshots in {dest}")
    snap = dest / a.snapshot if a.snapshot else snaps[-1]
    plan = []
    for line in (snap / "MANIFEST.sha256").read_text().splitlines():
        digest, rel = line.split("  ", 1)
        src = snap / rel
        if sha(src) != digest:
            raise h.Fail(f"snapshot {snap.name} is corrupt: {rel} does not match its manifest")
        target = Path(h.git(main, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude")) \
            if rel == "git-info-exclude" else main / rel
        state = "new" if not target.exists() else "same" if sha(target) == digest else "overwrite"
        plan.append((src, target, state))
    for _, target, state in plan:
        print(f"{state:9} {target}")
    if not a.apply:
        print(f"DRY RUN from {snap.name}: nothing written. Re-run with --apply in your own terminal.")
        return 0
    try:
        with open("/dev/tty") as tty:
            sys.stdout.write(f"Type the repo name ({main.name}) to restore: ")
            sys.stdout.flush()
            typed = tty.readline().strip()
    except OSError:
        raise h.Fail("restore --apply needs the owner's own terminal (no tty here)")
    if typed != main.name:
        raise h.Fail("confirmation did not match; nothing written")
    for src, target, state in plan:
        if state != "same":
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
    print(f"RESTORED {sum(s != 'same' for *_, s in plan)} file(s) from {snap.name}")
    return 0


# ---------------------------------------------------------------- CLI

def register(sub, h) -> None:
    def bind(fn):
        return lambda a: fn(a, h)

    s = sub.add_parser("inspect", help="print repo facts for /harness:harness-init (JSON)")
    s.set_defaults(fn=bind(cmd_inspect))

    s = sub.add_parser("bootstrap", help="write .harness/ config, excludes and secret deny rules")
    s.add_argument("--policy", required=True, choices=["team", "solo"],
                   help="team: harness files git-excluded and backed up; solo: committed")
    s.add_argument("--adapter", default="generic", choices=["generic", "ios", "api"])
    s.add_argument("--money", choices=["yes", "no"], default="no", help="does the app move money or value")
    s.add_argument("--base")
    s.add_argument("--copy", nargs="*", help="untracked files copied into each worktree (e.g. .env)")
    s.add_argument("--set", nargs="*", action="extend", metavar="SECTION.KEY=VALUE",
                   help="section.key=value; repeat the flag or pass several values after one")
    s.set_defaults(fn=bind(cmd_bootstrap))

    s = sub.add_parser("doctor", help="check this repo is ready for runs")
    s.add_argument("--full", action="store_true", help="also do a worktree round trip with setup + tests on base")
    s.set_defaults(fn=bind(cmd_doctor))

    s = sub.add_parser("backup", help="snapshot local harness files (hub backups/<repo>/<date>/ when linked; else ~/.harness)")
    s.add_argument("--dest")
    s.set_defaults(fn=bind(cmd_backup))

    s = sub.add_parser("restore", help="restore a snapshot (dry run unless --apply, typed confirm)")
    s.add_argument("--dest")
    s.add_argument("--snapshot")
    s.add_argument("--apply", action="store_true")
    s.set_defaults(fn=bind(cmd_restore))

"""Per-repo setup commands for harness.py: inspect, bootstrap, doctor, backup, restore.

Registered into harness.py's CLI by `register(sub)`.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import sys
from pathlib import Path

import approval
import ci_workflow
import core
import docs_pass
import plugin_freshness
import risk

_HOOK_LAUNCH = Path(__file__).resolve().parents[3] / "hooks" / "launch.py"


def _hook_launch():
    """Load hooks/launch.py (doctor names the interpreter it would use)."""
    spec = importlib.util.spec_from_file_location("harness_hook_launch", _HOOK_LAUNCH)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod

MONEY_WORDS = r"(?i)\b(payment|wallet|transfer|withdraw|deposit|checkout|purchase|StoreKit|SKPayment|Stripe|balance|sign(ing)?Transaction)\b"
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
    if isinstance(v, dict):  # `[docs] watch`
        return "{ " + ", ".join(f"{json.dumps(k)} = {toml_value(x)}" for k, x in v.items()) + " }"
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
    p = core.git_run(main, "ls-files")
    return p.stdout.splitlines()


def base_ref(main: Path, repo: dict) -> str:
    """The configured remote base, or the local branch when the remote one is not here."""
    remote = f"{repo['remote']}/{repo['base']}"
    return repo["base"] if core.git_run(main, "rev-parse", "--verify", "--quiet", remote).returncode else remote


def files_at(main: Path, ref: str) -> list[str]:
    p = core.git_run(main, "ls-tree", "-r", "--name-only", "-z", ref, errors="replace")
    if p.returncode:
        raise core.Usage(f"cannot list the files at {ref}: {p.stderr.strip()}")
    return [path for path in p.stdout.split("\0") if path]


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

def docs_watch(main: Path, base: str) -> dict[str, str]:
    """`[docs] watch` rules to offer, from the files `doctor` would check them against."""
    try:
        repo = dict(core.load_config(main, check_adapter=False)["repo"])
        if not (main / core.CONFIG_PATH).exists():
            repo["base"] = base
        ref = base_ref(main, repo)
        files = files_at(main, ref)
    except core.Usage:  # nothing is committed yet, or the config cannot be read: the other facts still help
        return {}
    return docs_pass.suggest(files, lambda path: core.git_run(main, "show", f"{ref}:{path}", errors="replace").stdout)


def cmd_inspect(a) -> int:
    main = core.main_root()
    files = tracked_files(main)
    found = core.load_adapter(core.DEFAULT_CONFIG["adapter"]["name"]).detect(main)
    authors = core.git_run(main, "shortlog", "-sne", "HEAD")
    remote = core.git_run(main, "remote", "get-url", "origin")
    head_ref = core.git_run(main, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    base = head_ref.stdout.strip().split("/", 1)[-1] if head_ref.returncode == 0 else \
        core.git_run(main, "branch", "--show-current").stdout.strip()
    money = []
    for f in files:
        if Path(f).suffix in {".swift", ".ts", ".tsx", ".js", ".py", ".go", ".rs", ".kt", ".java"}:
            try:
                if re.search(MONEY_WORDS, (main / f).read_text(errors="ignore")):
                    money.append(f)
            except OSError:
                pass
    secrets = [f for f in os.listdir(main) if core.is_secret(f)]
    facts = {
        "main": str(main), "base": base or "main", "remote": remote.stdout.strip(),
        "authors": len([l for l in authors.stdout.splitlines() if l.strip()]),
        "detected": found, **{f"{ad.name}_markers": ad.markers(main, files) for ad in core.all_adapters() if ad.markers},
        "money_files": money[:15], "money_count": len(money),
        "guides": [g for g in GUIDES if (main / g).exists()],
        "ci": [f for f in files if f.startswith(".github/workflows/")],
        "untracked_secret_files": secrets,
        "docs_watch": docs_watch(main, base or "main"),
        "has_config": (main / ".harness" / "config.toml").exists(),
    }
    print(json.dumps(facts, indent=2))
    return 0


# ---------------------------------------------------------------- bootstrap

def cmd_bootstrap(a) -> int:
    main = core.main_root()
    cfg = core.load_config(main, check_adapter=False)  # `--adapter` replaces the name below
    cfg["repo"]["policy"] = a.policy
    if a.base:
        cfg["repo"]["base"] = a.base
    cfg["adapter"]["name"] = a.adapter
    cfg.setdefault("app", {})["moves_value"] = a.money == "yes"  # turns on the iOS tap guard
    ad = core.load_adapter(a.adapter)
    if a.copy is not None:
        copy = list(a.copy)
    else:
        copy = list(cfg.get("worktree", {}).get("copy", []))
        # Adapter may wire stack-specific defaults (e.g. API secrets → worktree.copy).
        if not copy:
            copy = list(ad.bootstrap_worktree_copy(main))
            if copy:
                print(f"WIRED worktree.copy from secret files: {', '.join(copy)}")
    cfg.setdefault("worktree", {})["copy"] = copy
    ad.seal_secret_excludes(main)
    for kv in a.set or []:
        if "=" not in kv or "." not in kv.split("=", 1)[0]:
            raise core.Usage(f"--set expects section.key=value, got {kv}")
        key, value = kv.split("=", 1)
        section, name = key.split(".", 1)
        if section == "docs":
            set_docs_rule(cfg, name, value.strip(), kv)
            continue
        if section == "probes":
            if not value.strip():  # an empty value removes the probe
                cfg.get("probes", {}).pop(name, None)
                continue
            check_probe(name, value)
        cfg.setdefault(section, {})[name] = value
    if a.ci:  # everything that can refuse it comes before the first write
        ci_workflow.refuse(main, cfg)
        harness = ci_workflow.pin(a.ci, main)
    write_toml(main / ".harness" / "config.toml", cfg)
    print(f"WROTE .harness/config.toml (policy {a.policy}, adapter {a.adapter})")

    checks = main / ".harness" / "review-checks.md"
    if not checks.exists():
        checks.write_text(REVIEW_CHECKS_HEADER)
        print("WROTE .harness/review-checks.md")

    if a.ci:
        ci_workflow.write(main, cfg, *harness)

    core.ensure_excludes(main)
    if a.policy == "team":
        add_exclude(main, ".harness/")
        print("EXCLUDED .harness/ via .git/info/exclude (team repo: harness files stay local; back them up)")

    settings = main / ".claude" / ("settings.local.json" if a.policy == "team" else "settings.json")
    patterns = secret_patterns(core.SECRET_GLOBS, cfg.get("secrets", {}).get("patterns"))
    try:
        added = install_secret_deny(main, settings, patterns)
    except DenyManifestError as e:
        raise core.Fail(str(e)) from e
    print(f"MERGED {added} secret deny rule(s) into {settings.relative_to(main)}")
    unapproved = approval.warning(main, cfg)
    if unapproved:
        print(f"{'UNCOMMITTED' if approval.solo(cfg) else 'UNAPPROVED'} {unapproved}. No run here is verified until then")
    return 0


def set_docs_rule(cfg: dict, name: str, doc: str, said: str) -> None:
    """`docs.watch.<glob>=<doc path>`. No doc removes the rule."""
    glob = name.removeprefix("watch.").strip()
    if not name.startswith("watch.") or not glob:
        raise core.Usage(f"--set takes one docs key, docs.watch.<glob>=<doc path>; got {said}")
    if docs_pass.malformed(docs_pass.watch(cfg)):
        raise core.Usage(f"{docs_pass.MALFORMED}. Fix it in {core.CONFIG_PATH} first")
    if doc:
        cfg.setdefault("docs", {}).setdefault("watch", {})[glob] = doc
    else:
        docs_pass.watch(cfg).pop(glob, None)


def check_probe(name: str, command: str) -> None:
    """Refuse a Probe that `harness probe` would refuse on every call."""
    if not re.fullmatch(r"[\w-]+", name):
        raise core.Usage(f"probe name `{name}`: letters, digits, `_` and `-` only")
    try:
        words = shlex.split(command)
    except ValueError as e:
        raise core.Usage(f"probes.{name}: {e}") from e
    if not any("{query}" in word for word in words):
        raise core.Usage(f"probes.{name} has no {{query}} slot")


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


def add_exclude(main: Path, entry: str) -> None:
    exclude = Path(core.git(main, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
    lines = exclude.read_text().splitlines() if exclude.exists() else []
    if entry not in lines:
        with exclude.open("a") as f:
            f.write(f"{entry}\n")


# ---------------------------------------------------------------- doctor

class Checkup:
    """What the doctor's checks read, and what two of them add to their own PASS line."""

    def __init__(self, main: Path, full: bool):
        self.main, self.full = main, full
        self.cfg = core.load_config(main, check_adapter=False)
        self.bad_adapter = core.adapter_problem(core.adapter_name(self.cfg))
        self.hooks_python = ""  # the Python the hooks run on
        self.tests_ran = ""     # how many tests the round trip ran


# Each check returns its problem, or '' when it passes.

def check_single_root(c: Checkup) -> str:
    top = core.git(Path.cwd(), "rev-parse", "--show-toplevel")
    return "" if Path(top).resolve() == c.main.resolve() else f"run from the main checkout, not {top}"


def check_python(c: Checkup) -> str:
    return "" if sys.version_info >= (3, 11) else f"python {sys.version.split()[0]} < 3.11"


def check_hooks_interpreter(c: Checkup) -> str:
    path, missing = _hook_launch().hooks_python()
    if not path:
        return missing
    c.hooks_python = path
    return ""


def check_config(c: Checkup) -> str:
    if not (c.main / ".harness" / "config.toml").exists():
        return "no .harness/config.toml (run /harness:harness-init)"
    if c.bad_adapter:
        return c.bad_adapter
    return "" if (c.cfg["commands"].get("test") or "").strip() else "no [commands] test configured"


def check_base(c: Checkup) -> str:
    remote, b = c.cfg["repo"]["remote"], c.cfg["repo"]["base"]
    if core.git_run(c.main, "remote", "get-url", remote).returncode:
        return f"no remote {remote}"
    p = core.git_run(c.main, "ls-remote", "--exit-code", "--heads", remote, b)
    return "" if p.returncode == 0 else f"base branch {b} not found on {remote}"


def check_gh(c: Checkup) -> str:
    p = core.gh("auth", "status", cwd=c.main)
    return "" if p.returncode == 0 else "gh is not authenticated (`gh auth login`)"


def check_tools(c: Checkup) -> str:
    missing = []
    for name in ("setup", "typecheck", "lint", "test"):
        cmd = (c.cfg["commands"].get(name) or "").strip()
        words = [w for w in cmd.split() if "=" not in w]
        if words and not shutil.which(words[0]):
            missing.append(f"{name}: `{words[0]}` not on PATH")
    return "; ".join(missing)


def check_excludes(c: Checkup) -> str:
    exclude = Path(core.git(c.main, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
    lines = exclude.read_text().splitlines() if exclude.exists() else []
    want = core.excludes() + ([".harness/"] if c.cfg["repo"].get("policy") == "team" else [])
    miss = [w for w in want if w not in lines]
    return f"missing from .git/info/exclude: {', '.join(miss)}" if miss else ""


def check_secret_deny(c: Checkup) -> str:
    rules = []
    for name in ("settings.json", "settings.local.json"):
        p = c.main / ".claude" / name
        if p.exists():
            rules += json.loads(p.read_text()).get("permissions", {}).get("deny", [])
    want = secret_deny_rules(secret_patterns(core.SECRET_GLOBS, c.cfg.get("secrets", {}).get("patterns")))
    miss = [d for d in want if d not in set(rules)]
    if not miss:
        return ""
    return f"{len(miss)} secret deny rule(s) missing, including {miss[0]} (re-run bootstrap)"


def check_tracked_secrets(c: Checkup) -> str:
    tracked = [f for f in tracked_files(c.main) if core.is_secret(f, c.cfg["secrets"].get("patterns", []))]
    return f"secret-looking files are tracked by git: {', '.join(tracked[:5])}" if tracked else ""


def check_probes(c: Checkup) -> str:
    found = []
    for name, command in c.cfg["probes"].items():
        try:
            problem = probe_problem(c.main, str(command))
        except ValueError as e:
            problem = str(e)
        if problem:
            found.append(f"{name}: {problem}")
    return "; ".join(found)


def check_docs(c: Checkup) -> str:
    return "; ".join(docs_pass.config_problems(c.cfg, files_at(c.main, base_ref(c.main, c.cfg["repo"]))))


def check_round_trip(c: Checkup) -> str:
    """Setup, typecheck and tests on the base, in a worktree of their own. Only with `--full`."""
    if not c.full:
        return ""
    root = c.main / ".worktrees" / "_doctor"
    log = c.main / ".harness" / "doctor" / "round-trip.log"
    if root.exists():
        core.git(c.main, "worktree", "remove", "--force", str(root))
    test_cmd = str(c.cfg["commands"].get("test") or "")
    typecheck = str(c.cfg["commands"].get("typecheck") or "")
    try:
        ad = core.load_adapter(core.adapter_name(c.cfg))
        with ad.trial(c.cfg, c.main, f"{test_cmd}\n{typecheck}") as values:
            for token, value in values.items():
                test_cmd, typecheck = test_cmd.replace(token, value), typecheck.replace(token, value)
            return "; ".join(run_on_base(c, ad, root, log, test_cmd, typecheck))
    finally:
        if root.exists():
            core.git(c.main, "worktree", "remove", "--force", str(root), check=False)
            core.git(c.main, "worktree", "prune", check=False)


def open_base_worktree(c: Checkup, root: Path, log: Path) -> list[str]:
    log.parent.mkdir(parents=True, exist_ok=True)
    core.git(c.main, "worktree", "add", "--quiet", "--detach", str(root), base_ref(c.main, c.cfg["repo"]))
    return core.prepare_worktree(c.main, c.cfg, root, log)


def run_on_base(c: Checkup, ad, root: Path, log: Path, test_cmd: str, typecheck: str) -> list[str]:
    """What went wrong. A clean run leaves its test count in `c.tests_ran`."""
    bad = [n for n in open_base_worktree(c, root, log) if n.startswith("WARN")]
    left = [slot.token for slot in core.slots() if slot.trial and slot.token in test_cmd]
    if left:
        return [*bad, f"test command still contains {' and '.join(left)}; the round trip did not run"]
    # iOS tests are `xcodebuild test-without-building`. The count is only
    # real after typecheck, the same order `checks` and base_test_count use.
    build = typecheck.replace("{root}", str(root)).strip()
    if build:
        build_log = log.parent / "typecheck.log"
        built = core.run_command(build, root, build_log)
        if built.get("raw_exit"):
            why = built.get("why") or f"exit {built['exit']}"
            return [*bad, f"typecheck failed on base ({why}) → {build_log}"]
    regex = str(c.cfg["commands"].get("tests_ran_regex") or "")
    res = core.run_command(test_cmd.replace("{root}", str(root)), root, log, regex, ad.count_tests)
    text = log.read_text() if log.exists() else ""
    n = res.get("tests_ran")
    failed = f"test command failed on base ({res.get('why', 'exit ' + str(res['exit']))}) → {log}"
    if res.get("did_not_run"):
        failed = f"test command failed on base (it did not run: {res['did_not_run']}) → {log}"
    if res.get("raw_exit"):
        bad.append(failed)
    elif n is not None and n < 0:
        bad.append("tests_ran_regex is empty: 0-tests-ran cannot be detected")
    elif n == 0 and regex and re.search(regex, text):
        bad.append(f"tests_ran_regex captured 0 tests → {log}")
    elif n == 0:
        bad.append(f"tests_ran_regex matched nothing → {log}")
    elif res["exit"]:
        bad.append(failed)
    elif isinstance(n, int) and n > 0:
        c.tests_ran = f"{n} test" if n == 1 else f"{n} tests"
    return bad


CHECKS = (
    ("main checkout (single root)", check_single_root),
    ("python ≥ 3.11", check_python),
    ("hooks interpreter", check_hooks_interpreter),
    ("config and adapter", check_config),
    ("base branch on remote", check_base),
    ("gh authenticated", check_gh),
    ("command tools on PATH", check_tools),
    ("git excludes", check_excludes),
    ("secret deny rules", check_secret_deny),
    ("no tracked secret files", check_tracked_secrets),
    ("probe scripts", check_probes),
    ("docs watch rules", check_docs),
    ("worktree round trip: setup + tests on base", check_round_trip),
)


def problem_of(check, *args) -> str:
    try:
        return check(*args) or ""
    except Exception as e:  # doctor reports, never crashes
        return str(e)


def core_checks(c: Checkup) -> list[tuple[str, str, str]]:
    """A row for each check: its name, its problem or '', and what a PASS adds."""
    rows = []
    for name, check in CHECKS:
        if not c.cfg.get({check_probes: "probes", check_docs: "docs"}.get(check, "repo")):
            continue  # nothing of the kind is configured
        problem = problem_of(check, c)
        detail = {check_hooks_interpreter: c.hooks_python, check_round_trip: c.tests_ran}.get(check, "")
        skipped = " (skipped; --full)" if check is check_round_trip and not c.full else ""
        rows.append((name + skipped, problem, detail if not problem else ""))
    return rows


def hub_warning(main: Path, cfg: dict) -> str:
    if not str(cfg.get("hub", {}).get("tasks_dir") or "").strip():
        return ""
    hub = hub_root(main)
    if hub is None:
        return "hub tasks_dir is set but no hub.toml was found; backups stay on this machine"
    if not core.git(hub, "remote", check=False).strip():
        return "hub has no remote; backups stay on this machine"
    return ""


def globs_warning(main: Path, cfg: dict) -> str:
    missing = risk.unmatched_globs(tracked_files(main), cfg)
    return f"glob matches no file: {', '.join(missing)}" if missing else ""


def plugin_warning() -> str:
    try:
        return plugin_freshness.plugin_warning(plugin_freshness.plugin_root())
    except Exception as e:  # a stale-plugin warning never fails doctor
        return f"could not read plugin git state: {e}"


def cmd_doctor(a) -> int:
    c = Checkup(core.main_root(), a.full)
    rows = core_checks(c)
    hub = hub_warning(c.main, c.cfg)
    if not c.bad_adapter:
        rows += [(name, problem_of(check), "") for name, check in
                 core.load_adapter(core.adapter_name(c.cfg)).doctor_checks(c.main, c.cfg)]
    for name, problem, detail in rows:
        print(f"{'FAIL' if problem else 'PASS'} {name}" + "".join(f" — {text}" for text in (problem, detail) if text))
    if hub:
        print(f"WARN hub remote — {hub}")
    for name, warning in (("committed config" if approval.solo(c.cfg) else "approved config", lambda: approval.warning(c.main, c.cfg)),
                          ("sensitive", lambda: globs_warning(c.main, c.cfg)),
                          ("plugin", plugin_warning)):
        text = warning()
        if text:
            print(f"WARN {name} — {text}")
    failed = any(problem for _, problem, _ in rows)
    print("DOCTOR FAIL" if failed else "DOCTOR OK")
    if c.bad_adapter:
        return 2  # as every other command does: nothing works until the name is fixed
    return 1 if failed else 0


# ---------------------------------------------------------------- backup and restore

def hub_root(main: Path) -> Path | None:
    """The hub that owns `[hub] tasks_dir`, or None when this repo has no hub."""
    raw = str((core.load_config(main).get("hub") or {}).get("tasks_dir") or "").strip()
    if not raw:
        return None
    start = Path(raw).expanduser()
    start = start.resolve() if start.is_absolute() else (main / start).resolve()
    for d in (start, *start.parents):
        if (d / "hub.toml").exists():
            return d
    return None


def backup_location(main: Path, dest: str | None) -> tuple[Path, Path | None]:
    """Snapshot directory, and the hub to commit into. `--dest` stays a plain folder."""
    if dest:
        return Path(dest).expanduser(), None
    hub = hub_root(main)
    if hub is not None:
        return hub / "backups" / main.name, hub
    return Path.home() / ".harness" / "backups" / main.name, None


def _hub_ignores_backups(hub: Path) -> None:
    check = core.git_run(hub, "check-ignore", "-q", "--", "backups")
    if check.returncode == 0:
        raise core.Fail("refused: the hub gitignore ignores backups/; snapshots must be committed")
    if check.returncode != 1:
        raise core.Fail(f"cannot tell whether the hub ignores backups/: {check.stderr.strip() or check.stdout.strip()}")


def _unstage_snapshot(hub: Path, rel: str) -> None:
    """Unstage one snapshot path. Other staged files and dirty tracked files stay."""
    if core.git_run(hub, "rev-parse", "-q", "--verify", "HEAD").returncode == 0:
        core.git_run(hub, "reset", "-q", "--", rel)
    else:
        core.git_run(hub, "rm", "-r", "--cached", "-q", "--ignore-unmatch", "--", rel)


def _rollback_hub_commit(hub: Path, snap: Path) -> None:
    """Drop the snapshot commit without touching unrelated hub work."""
    rel = snap.relative_to(hub).as_posix()
    parent = core.git_run(hub, "rev-parse", "-q", "--verify", "HEAD~1")
    if parent.returncode == 0:
        core.git(hub, "reset", "-q", "--soft", "HEAD~1")
    else:
        core.git(hub, "update-ref", "-d", "HEAD")
    _unstage_snapshot(hub, rel)
    if snap.exists():
        shutil.rmtree(snap)


def _push_hub(hub: Path, *, fresh: bool) -> str:
    """Push HEAD. Returns 'unpushed', 'pushed', or 'uptodate'. Does not roll back."""
    remotes = [name for name in core.git(hub, "remote", check=False).split() if name]
    if not remotes:
        return "unpushed"
    remote = "origin" if "origin" in remotes else remotes[0]
    pushed = core.git_run(hub, "push", remote, "HEAD")
    if pushed.returncode != 0:
        detail = pushed.stderr.strip() or pushed.stdout.strip()
        if fresh:
            raise core.Fail(f"snapshot committed but push to {remote} failed: {detail}")
        raise core.Fail(f"existing snapshot could not be pushed to {remote}: {detail}")
    if "up-to-date" in (pushed.stderr + pushed.stdout):
        return "uptodate"
    print(f"PUSHED {remote}")
    return "pushed"


def _publish_snapshot(hub: Path, snap: Path, repo: str) -> None:
    rel = snap.relative_to(hub).as_posix()
    # -f: a hub ignore such as __pycache__/ or *.local.json must not drop a file the manifest lists.
    core.git(hub, "add", "-f", "--", rel)
    staged = set(core.git(hub, "diff", "--cached", "--name-only", "--", rel).splitlines())
    missing = [p.relative_to(hub).as_posix() for p in sorted(snap.rglob("*"))
               if p.is_file() and p.relative_to(hub).as_posix() not in staged]
    if missing:
        _unstage_snapshot(hub, rel)
        raise core.Fail(f"refused: {missing[0]} was not staged for the hub commit")
    core.git(hub, "commit", "-q", "-m", f"backup {repo} {snap.name}", "--", rel)
    try:
        state = _push_hub(hub, fresh=True)
    except (core.Fail, core.Usage):
        _rollback_hub_commit(hub, snap)
        raise
    if state == "unpushed":
        print("NOT PUSHED hub has no remote")


def take_snapshot(dest: str | None = None) -> int:
    main = core.main_root()
    files = snapshot_sources(main)
    exclude = Path(core.git(main, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"))
    pairs = [(f, f.relative_to(main)) for f in files]
    if exclude.exists():
        pairs.append((exclude, Path("git-info-exclude")))
    extra = core.load_config(main)["secrets"].get("patterns", [])
    for src, rel in pairs:
        if core.is_secret(str(rel), extra) or rel.suffix == ".log":
            raise core.Fail(f"refused: {rel} looks like a secret or log file")
        text = src.read_text(errors="ignore")
        for pattern, what in core.SECRET_VALUES:
            if re.search(pattern, text):
                raise core.Fail(f"refused: {rel} contains what looks like {what}; remove it and retry")
    manifest = "".join(f"{sha(src)}  {rel}\n" for src, rel in pairs)
    folder, hub = backup_location(main, dest)
    snaps = sorted(p for p in folder.glob("*") if (p / "MANIFEST.sha256").exists()) if folder.exists() else []
    if snaps and (snaps[-1] / "MANIFEST.sha256").read_text() == manifest:
        if hub is not None:
            _push_hub(hub, fresh=False)  # a remote added after the last snapshot still receives it
        print(f"SKIP unchanged since {snaps[-1].name}")
        return 0
    if hub is not None:
        _hub_ignores_backups(hub)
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
            _publish_snapshot(hub, snap, main.name)
        except (core.Fail, core.Usage):
            # A failed commit leaves the copy untracked; a failed push already rolled the commit back.
            rel = snap.relative_to(hub).as_posix()
            _unstage_snapshot(hub, rel)
            if snap.exists():
                shutil.rmtree(snap)
            raise
    print(f"BACKED UP {len(pairs)} file(s) → {snap}")
    return 0


def cmd_backup(a) -> int:
    return take_snapshot(a.dest)


def cmd_restore(a) -> int:
    main = core.main_root()
    dest = backup_location(main, a.dest)[0]
    snaps = sorted(p for p in dest.glob("*") if (p / "MANIFEST.sha256").exists()) if dest.exists() else []
    if not snaps:
        raise core.Usage(f"no snapshots in {dest}")
    snap = dest / a.snapshot if a.snapshot else snaps[-1]
    plan = []
    for line in (snap / "MANIFEST.sha256").read_text().splitlines():
        digest, rel = line.split("  ", 1)
        src = snap / rel
        if sha(src) != digest:
            raise core.Fail(f"snapshot {snap.name} is corrupt: {rel} does not match its manifest")
        target = Path(core.git(main, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude")) \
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
        raise core.Fail("restore --apply needs the owner's own terminal (no tty here)")
    if typed != main.name:
        raise core.Fail("confirmation did not match; nothing written")
    for src, target, state in plan:
        if state != "same":
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
    print(f"RESTORED {sum(s != 'same' for *_, s in plan)} file(s) from {snap.name}")
    return 0


# ---------------------------------------------------------------- CLI

def register(sub) -> None:
    s = sub.add_parser("inspect", help="print repo facts for /harness:harness-init (JSON)")
    s.set_defaults(fn=cmd_inspect)

    s = sub.add_parser("bootstrap", help="write .harness/ config, excludes and secret deny rules")
    s.add_argument("--policy", required=True, choices=["team", "solo"],
                   help="team: harness files git-excluded and backed up; solo: committed")
    s.add_argument("--adapter", default=core.DEFAULT_CONFIG["adapter"]["name"], choices=[ad.name for ad in core.all_adapters()])
    s.add_argument("--money", choices=["yes", "no"], default="no", help="does the app move money or value")
    s.add_argument("--base")
    s.add_argument("--copy", nargs="*", help="untracked files copied into each worktree (e.g. .env)")
    s.add_argument("--ci", nargs="?", const="installed", metavar="OWNER/REPO@COMMIT",
                   help="also write the workflow that runs the Verifier's checks and Proof replay on each run's PR. It "
                        "pins the harness to this checkout's commit, or to the one given")
    s.add_argument("--set", nargs="*", action="extend", metavar="SECTION.KEY=VALUE",
                   help="section.key=value; repeat the flag or pass several values after one")
    s.set_defaults(fn=cmd_bootstrap)

    s = sub.add_parser("doctor", help="check this repo is ready for runs")
    s.add_argument("--full", action="store_true", help="also do a worktree round trip with setup + tests on base")
    s.set_defaults(fn=cmd_doctor)

    s = sub.add_parser("backup", help="snapshot local harness files (hub backups/<repo>/<date>/ when linked; else ~/.harness)")
    s.add_argument("--dest")
    s.set_defaults(fn=cmd_backup)

    s = sub.add_parser("restore", help="restore a snapshot (dry run unless --apply, typed confirm)")
    s.add_argument("--dest")
    s.add_argument("--snapshot")
    s.add_argument("--apply", action="store_true")
    s.set_defaults(fn=cmd_restore)

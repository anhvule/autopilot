"""Shared fixture: a temp main checkout with a bare origin, a harness config and one contract."""
import copy
import functools
import hashlib
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import textwrap
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
HARNESS = PLUGIN / "skills" / "build" / "scripts" / "harness.py"
HOOKS = PLUGIN / "hooks"
LAUNCH = HOOKS / "launch.py"
GUARD = HOOKS / "guard.py"
SESSION_END = HOOKS / "api_session_end.py"
FAKE_GH = Path(__file__).resolve().parent / "fake_gh.py"
FAKE_CLAUDE = Path(__file__).resolve().parent / "fake_claude.py"

# Runs a script as a Python that says it is 3.9, so a test needs no old one installed.
AS_OLD_PYTHON = ("-I", "-c", "import runpy, sys; sys.version_info = (3, 9, 6, 'final', 0); sys.argv = sys.argv[1:]; "
                 "runpy.run_path(sys.argv[0], run_name='__main__')")

# What an agent session sets; the owner's own terminal has none of it.
AGENT_ENVS = ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID", "HARNESS_SESSION", "HARNESS_API_SESSION",
              "CLAUDE_PID")

# After a commit, a fetch or a push, git tidies the repo in a process that outlives the command. Its lock file
# (`objects/maintenance.lock`) came and went while `remembered` copied a repo, and the copy failed. So it is off.
NO_MAINTENANCE = {"maintenance.auto": "false", "gc.auto": "0"}

GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
           # For every repo a command is run in. The repo that receives a push does not get these: see `Repo._make`.
           "GIT_CONFIG_COUNT": str(len(NO_MAINTENANCE)),
           **{f"GIT_CONFIG_{part}_{n}": text for n, pair in enumerate(NO_MAINTENANCE.items())
              for part, text in zip(("KEY", "VALUE"), pair)}}

CONFIG = """
[repo]
base = "main"
branch_prefix = "harness/"

[commands]
test = {test}
tests_ran_regex = "Ran (\\\\d+) tests"
"""

REPO_REALITY = """## Repo reality
| Assumes | Where |
| --- | --- |
| Greeting | README.md:1 |
"""

CONTRACT = """# ABC-1 — Greeting
Repo: demo · Size: S

## Goal
Users see a greeting.

## Acceptance
1. greet() returns "hi"
2. README mentions greet

## Open
none

""" + REPO_REALITY


KEPT = tempfile.TemporaryDirectory(prefix="harness-tests-")  # every Repo of this process, and what `remembered` keeps


class Folder:
    """One Repo's temp folder. A closed one's path goes to the next Repo: a run's files hold absolute paths, so what
    a step made can be copied back only to where it was made."""
    free: list[str] = []
    made = 0

    def __init__(self):
        if not Folder.free:
            Folder.made += 1
            Folder.free.append(str(Path(KEPT.name) / f"repo{Folder.made}"))
        self.name, self.open = Folder.free.pop(), True
        os.mkdir(self.name)

    def cleanup(self):
        if self.open:
            self.open = False
            try:
                shutil.rmtree(self.name)
            except OSError:
                return  # something still writes there: no other Repo gets this path
            Folder.free.append(self.name)


def digest(folder: str) -> str:
    """Every name, mode and byte under a folder."""
    found = hashlib.sha256()
    for at, dirs, names in os.walk(folder):
        dirs.sort()
        for name in sorted(dirs + names):
            path = os.path.join(at, name)
            mode = os.lstat(path).st_mode
            data = b""
            if stat.S_ISLNK(mode):
                data = os.fsencode(os.readlink(path))
            elif stat.S_ISREG(mode):
                data = Path(path).read_bytes()
            found.update(f"{os.path.relpath(path, folder)}\0{mode}\0{len(data)}\0".encode() + data)
    return found.hexdigest()


PLAIN = (str, bytes, int, float, tuple, list, dict, set, Path, type(None))


def inputs(self) -> tuple[list, list]:
    """What a step can read apart from files, environment and arguments: its class's attributes and helpers, and the
    object's own attributes. A name with `_` is not compared. An attribute that cannot be compared is refused."""
    skip = set(dir(unittest.TestCase))
    names = {name for cls in type(self).__mro__[:-1] for name in vars(cls)
             if name not in skip and not name.startswith("__")
             and not (name.startswith("test") and callable(getattr(cls, name)))}
    shared = [(name, repr(getattr(type(self), name, None))) for name in sorted(names)]
    own = []
    for name, value in sorted(vars(self).items()):
        if name.startswith("_") or isinstance(value, (Repo, Folder)):
            continue
        if not isinstance(value, PLAIN):
            raise AssertionError(f"a remembered step cannot compare {name}: start its name with _ if no step reads it")
        own.append((name, value))
    return shared, own


def remembered(step):
    """A set-up step on a Repo that leaves only files. It runs once in this process for the same files, environment and
    arguments; after that, what it left is copied, and it returns what it returned. Anything else runs it.

    What the step can read from the test and its class is compared too: see `inputs`."""
    made = {}

    @functools.wraps(step)
    def run(self, *args, **kwargs):
        repo = self if isinstance(self, Repo) else self.r
        folder = repo.tmp.name
        read = inputs(self)
        key = repr((folder, digest(folder), sorted(repo.env.items()), read, args, sorted(kwargs.items())))
        if key in made:
            kept, result = made[key]
            shutil.rmtree(folder)
            shutil.copytree(kept, folder, symlinks=True)
            return result
        cleanups = getattr(self, "_cleanups", ())
        before = dict(repo.env), dict(vars(self)), len(cleanups), copy.deepcopy(read)
        result = step(self, *args, **kwargs)
        if before != (repo.env, vars(self), len(cleanups), inputs(self)):
            raise AssertionError(f"{step.__name__} is remembered, so it may change only files")
        kept = tempfile.mkdtemp(dir=KEPT.name)
        shutil.copytree(folder, kept, symlinks=True, dirs_exist_ok=True)
        made[key] = kept, result
        return result
    return run


class Repo:
    def __init__(self, tests_ran: int = 3, contract: str = CONTRACT, test_cmd: str = "", files: dict | None = None):
        self.tmp = Folder()
        base = Path(self.tmp.name).resolve()
        self.origin, self.main = base / "origin.git", base / "main"
        self.gh_state = base / "gh.json"
        self.env = {**os.environ, **GIT_ENV, "FAKE_GH_STATE": str(self.gh_state),
                    "HARNESS_GH": f"{shlex.quote(sys.executable)} {shlex.quote(str(FAKE_GH))}",
                    "HARNESS_TRANSCRIPTS": str(base / "transcripts")}
        fake = base / "fake-keychain"
        fake.mkdir()
        (fake / "security").write_text("#!/bin/sh\nexit 44\n")  # a Mac's real Keychain is never touched
        (fake / "security").chmod(0o755)
        self.env.update(HARNESS_HOME=str(base / "home"), PATH=f"{fake}{os.pathsep}{self.env['PATH']}")
        self._make(test_cmd or f"python3 -c \"print('Ran {tests_ran} tests')\"", contract, files or {})

    @remembered
    def _make(self, test_cmd: str, contract: str, files: dict):
        base = self.origin.parent
        self.sh("git", "init", "-q", "--bare", "-b", "main", str(self.origin), cwd=base)
        self.sh("git", "clone", "-q", str(self.origin), str(self.main), cwd=base)
        for repo in (self.origin, self.main):  # in their own config: git hands the origin none of GIT_CONFIG_COUNT
            for name, value in NO_MAINTENANCE.items():
                self.sh("git", "-C", str(repo), "config", name, value)
        (self.main / "README.md").write_text("demo\n")
        (self.main / ".harness").mkdir()
        (self.main / ".harness" / "config.toml").write_text(CONFIG.replace("{test}", json.dumps(test_cmd)))
        for rel, text in files.items():
            (self.main / rel).write_text(text)
        (self.main / ".harness" / "review-checks.md").write_text("### RC-1 Errors carry a code\n")
        (self.main / "tickets").mkdir()
        (self.main / "tickets" / "ABC-1.md").write_text(contract)
        self.sh("git", "add", "README.md", ".harness", "tickets", *files)
        self.sh("git", "commit", "-q", "-m", "init")
        self.sh("git", "push", "-q", "origin", "main")

    def sh(self, *cmd, cwd=None):
        p = subprocess.run(cmd, cwd=cwd or self.main, env=self.env, capture_output=True, text=True)
        if p.returncode:
            raise AssertionError(f"{cmd} failed: {p.stderr}")
        return p.stdout.strip()

    def h(self, *args, cwd=None, raw=False):
        """Run harness.py; returns (exit code, stdout+stderr).

        A `pr` body that has no `## Risk` gets the section `harness risk` prints, so a test about
        something else need not spell it out. `raw` sends the body as written.
        """
        if not raw and args[:1] == ("pr",) and "--body-file" in args:
            self._add_risk(args[1], Path(args[args.index("--body-file") + 1]), cwd or self.main)
        p = subprocess.run([sys.executable, str(HARNESS), *args], cwd=cwd or self.main,
                           env=self.env, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def token(self, verb, *args, key="ABC-1"):
        """Mint an Owner token as the owner does: from a terminal that no run holds and no agent started."""
        lock, aside = self.main / "task" / key / ".lock", self.main / "task" / key / ".lock-aside"
        env = {k: v for k, v in self.env.items() if k not in AGENT_ENVS}
        if lock.exists():
            lock.rename(aside)
        try:
            p = subprocess.run([sys.executable, str(HARNESS), "owner-token", key, verb, *args], cwd=self.main, env=env,
                               capture_output=True, text=True)
        finally:
            if aside.exists():
                aside.rename(lock)
        return p.returncode, p.stdout + p.stderr

    def owner(self, verb, *args, key="ABC-1"):
        """The owner's answer: mint a token, then apply the verb with nothing but what it is about."""
        code, out = self.token(verb, *args, key=key)
        if code:
            return code, out
        if verb == "clear":
            return self.h("wait", key, "clear")
        about = {"device-result": args[:2], "waive": args[:1], "accept-retry-pass": args[:3]}.get(verb, ())
        return self.h("owner", key, verb, *about)

    def _add_risk(self, key, body: Path, cwd):
        body = body if body.is_absolute() else Path(cwd) / body
        if body.is_file() and "## Risk" not in body.read_text():
            # A default undo, so a test about something else need not invent one.
            _code, undo = self.h("state", key, "--get", "undo")
            args = ("risk", key) if undo.strip() else ("risk", key, "--undo", "revert the PR")
            code, section = self.h(*args)
            if code == 0:
                body.write_text(body.read_text() + "\n" + section)

    def force_state(self, key="ABC-1", **values):
        """Write state.yaml directly, for a test that needs a state no command would reach here."""
        path = self.main / "task" / key / "state.yaml"
        state = dict(line.split(": ", 1) if ": " in line else (line.rstrip(":"), "")
                     for line in path.read_text().splitlines())
        path.write_text("".join(f"{k}: {v}\n" for k, v in {**state, **values}.items()))

    @property
    def run_dir(self):
        return self.main / "task" / "ABC-1"

    @property
    def root(self):
        return self.main / ".worktrees" / "ABC-1"

    def write(self, rel, text, root=None):
        p = (root or self.root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
        return p

    def commit(self, *paths, msg="change"):
        self.sh("git", "-C", str(self.root), "add", *paths)
        self.sh("git", "-C", str(self.root), "commit", "-q", "-m", msg)
        return self.sh("git", "-C", str(self.root), "rev-parse", "HEAD")

    def review(self, kind, head, findings=(), n=1, start=None):
        body = {"kind": kind, "head": head, "findings": list(findings)}
        if start is not None:
            body["from"] = start
        p = self.run_dir / "reports" / f"review-{n}-{kind}.json"
        p.write_text(json.dumps(body))
        return str(p)

    def guard(self, tool, tool_input, cwd=None, env=None, event_extra=None, old=False):
        """Run the PreToolUse hook the way hooks.json does: through launch.py. `old` starts it on a Python 3.9."""
        event = {"tool_name": tool, "tool_input": tool_input, "cwd": str(cwd or self.main)}
        if event_extra:
            event.update(event_extra)
        run_env = {**self.env, **(env or {})}
        p = subprocess.run(
            [sys.executable, *(AS_OLD_PYTHON if old else ("-I",)), str(LAUNCH), str(GUARD)],
            input=json.dumps(event),
            env=run_env,
            capture_output=True,
            text=True,
        )
        return p.returncode, p.stderr

    def session_end(self, event=None, env=None, old=False):
        """Run the SessionEnd hook through launch.py (--session-end)."""
        payload = json.dumps(event or {"cwd": str(self.main)})
        run_env = {**self.env, **(env or {})}
        p = subprocess.run(
            [sys.executable, *(AS_OLD_PYTHON if old else ("-I",)), str(LAUNCH), "--session-end", str(SESSION_END)],
            input=payload,
            env=run_env,
            capture_output=True,
            text=True,
            cwd=self.main,
        )
        return p.returncode, p.stdout + p.stderr

    def close(self):
        self.tmp.cleanup()


def asks_again(verb: str, ticket: str = "ABC-1") -> tuple[str, str]:
    """For `racing`: the run asks a newer question, and the owner makes a token for it in a terminal."""
    ask = ("review_rounds.open_cap(r, 4, 'def', 'ended')" if verb == "another-round" else
           "r.set(waiting='owner', waiting_reason='may I DROP THE TABLE?', waiting_since=core.now())")
    return "-c", (f"import sys; sys.path.insert(0, {str(HARNESS.parent)!r}); import core, owner_token, review_rounds; "
                  f"r = core.Run({ticket!r}); {ask}; "
                  f"owner_token.mint(r, {verb!r}, {{'words': 'yes in a terminal'}}, 'owner')")


def racing(repo: Repo, *meanwhile: str, first: bool = False) -> Path:
    """A harness.py that is raced: as soon as its command has used an Owner token, another process runs `harness
    <meanwhile>`, or `python <meanwhile>` when that starts with `-c`. Only then does the command go on.
    With `first`, that process runs before the command has read anything."""
    other = [sys.executable, *([] if meanwhile[0] == "-c" else [str(HARNESS)]), *meanwhile]
    path = repo.main.parent / "raced_harness.py"
    path.write_text(textwrap.dedent(f"""\
        import subprocess, sys
        sys.path.insert(0, {str(HARNESS.parent)!r})
        import harness, verification
        spend = verification.spend

        def raced(*args):
            used = spend(*args)
            subprocess.run({other!r}, capture_output=True)
            return used

        if {first!r}:
            raced = spend
            subprocess.run({other!r}, capture_output=True)
        verification.spend = raced
        sys.exit(harness.main())
        """))
    return path


def fake_python_bin(dir_path: Path, name: str, version: str | None = None, real: str | None = None) -> Path:
    """Write a PATH entry that reports `version` to launch.py, or execs `real`."""
    dir_path.mkdir(parents=True, exist_ok=True)
    path = dir_path / name
    if real:
        path.write_text(f"#!/bin/sh\nexec {shlex.quote(real)} \"$@\"\n")
    else:
        # Report a fixed version for `python -c '…version_info…'`; refuse everything else.
        path.write_text(textwrap.dedent(f"""\
            #!/bin/sh
            case "$*" in
              *version_info*)
                echo {shlex.quote(version or "3.9")}
                exit 0
                ;;
            esac
            echo "fake {name} cannot run hooks" >&2
            exit 1
            """))
    path.chmod(0o755)
    return path

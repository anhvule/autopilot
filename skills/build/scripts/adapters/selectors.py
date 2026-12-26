"""Which tests a runner's command selects, whatever other flags it carries.

An adapter exposes `selected_tests(words)`: a hashable name for the tests one simple command runs,
or None when it does not know the program. The core compares two Proofs by it.

Each runner lists its flags in three groups. `picks` narrow the tests. `weak` ones (a config, a test
plan) can stand for a different set, so they count only when nothing else narrows it. `takes` are
other flags whose value is the next word, listed so that word is not read as a test. Any flag not
listed changes how the tests run, not which, and is dropped.
"""
from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import NamedTuple

ASSIGN = re.compile(r"^[A-Za-z_]\w*=")
_PYTHON = re.compile(r"^python[\d.]*$")
_RUN_WITH = {"uv", "poetry", "pipenv", "pdm", "hatch", "rye"}
_EXEC_WITH = {"npx", "bunx", "pnpx"}
_PACKAGE_MANAGERS = {"npm", "pnpm", "yarn", "bun"}
_NODE_RUNNERS = {"vitest", "jest"}


class Runner(NamedTuple):
    picks: frozenset = frozenset()   # take a value and narrow the tests
    bare: frozenset = frozenset()    # take none and narrow the tests
    weak: frozenset = frozenset()    # take a value; count only when nothing else narrows
    takes: frozenset = frozenset()   # take a value and narrow nothing


def _f(text: str) -> frozenset:
    return frozenset(text.split())


RUNNERS = {
    "pytest": Runner(
        picks=_f("-k -m --deselect --ignore --ignore-glob"),
        bare=_f("--lf --last-failed --pyargs"),
        weak=_f("-c --config-file --rootdir"),
        takes=_f("-p -n --numprocesses --dist --tb -o --override-ini --maxfail -W --pythonwarnings --junitxml "
                 "--junit-xml --durations --durations-min --log-level --log-cli-level --log-file --cov-report "
                 "--cov-config --timeout --color --capture -r --basetemp --confcutdir --import-mode --reruns "
                 "--count --verbosity --show-capture")),
    "unittest": Runner(picks=_f("-k -s --start-directory -p --pattern -t --top-level-directory"),
                       takes=_f("--durations")),
    "vitest": Runner(
        picks=_f("-t --testNamePattern --project --exclude --dir --shard"),
        weak=_f("-c --config -r --root --workspace"),
        takes=_f("--reporter --outputFile --retry --pool --environment --testTimeout --hookTimeout --maxWorkers "
                 "--minWorkers --mode --bail")),
    "jest": Runner(
        picks=_f("-t --testNamePattern --testPathPattern --testPathPatterns --testPathIgnorePatterns "
                 "--selectProjects --ignoreProjects --shard"),
        bare=_f("-o --onlyChanged -f --onlyFailures"),
        weak=_f("-c --config --rootDir"),
        takes=_f("-w --maxWorkers --reporters --testTimeout --outputFile --coverageReporters --coverageDirectory "
                 "--env --bail")),
    "go": Runner(
        picks=_f("-run -skip -bench -fuzz"),
        weak=_f("-tags -C"),
        takes=_f("-count -timeout -p -parallel -cpu -coverprofile -covermode -coverpkg -o -exec -benchtime "
                 "-shuffle -vet -ldflags -gcflags -mod")),
    "cargo": Runner(
        picks=_f("-p --package --test --bin --example --bench --exclude --skip"),
        bare=_f("--lib --bins --tests --examples --benches --doc --workspace --all --exact --ignored "
                "--include-ignored"),
        weak=_f("--manifest-path --features -F"),
        takes=_f("-j --jobs --target --target-dir --profile --color --message-format --test-threads --format "
                 "--config -Z")),
    "swift": Runner(
        picks=_f("--filter --skip -s --specifier --test-product"),
        weak=_f("--package-path"),
        takes=_f("-c --configuration --build-path --scratch-path -j --jobs --num-workers --xunit-output "
                 "--triple --sdk -Xswiftc -Xcc -Xlinker")),
}


def name_of(word: str) -> str:
    return PurePosixPath(word).name


def unwrap(words: list[str]) -> list[str]:
    """The command itself, without assignments, `env`, `uv run`, `npx`, `python -m` and the like."""
    while words:
        name = name_of(words[0])
        if ASSIGN.match(words[0]) or name in ("env", "command", "time", "nohup", "xcrun"):
            words = words[1:]
        elif name == "timeout" and len(words) > 2:
            words = words[2:]
        elif name in _RUN_WITH and words[1:2] == ["run"]:
            words = _past_flags(words[2:])
        elif name in _EXEC_WITH:
            words = _past_flags(words[1:])
        elif name in _PACKAGE_MANAGERS and words[1:2] in (["exec"], ["dlx"], ["x"]):
            words = _past_flags(words[2:])
        elif name in _PACKAGE_MANAGERS and len(words) > 1 and words[1] in _NODE_RUNNERS:
            words = words[1:]
        elif _PYTHON.match(name) and (module := _module_words(words)):
            words = module
        else:
            break
    return words


def _past_flags(words: list[str]) -> list[str]:
    while words and words[0].startswith("-"):
        words = words[1:]
    return words


def _module_words(words: list[str]) -> list[str]:
    """`python -B -m pytest x` → `pytest x`. Empty when python runs a script or `-c`."""
    i = 1
    while i < len(words) and words[i].startswith("-"):
        if words[i] == "-m":
            return words[i + 1:]
        if words[i] == "-c":
            return []
        i += 2 if words[i] in ("-X", "-W") else 1
    return []


def _xcode(words: list[str]) -> tuple | None:
    """Xcode's own selectors, which mean the same in front of any wrapper script."""
    picked, plans = set(), set()
    for i, word in enumerate(words):
        following = words[i + 1] if i + 1 < len(words) else ""
        m = re.match(r"-(only|skip)-testing(?::(.*))?$", word)
        if m:
            picked.add(f"{m.group(1)}:{(m.group(2) or following).removesuffix('()')}")
        elif word == "-testPlan":
            plans.add(f"plan:{following}")
    if not picked:
        return None
    named = any(p.startswith("only:") for p in picked)
    return ("xcode", name_of(words[0]), *sorted(picked if named else picked | plans))


def _path(word: str) -> str:
    word = word.removeprefix("./")
    return word.rstrip("/") or word


def selected_tests(words: list[str]) -> tuple | None:
    """The tests this one command runs, or None when the program is not a known test runner."""
    words = unwrap(words)
    if not words:
        return None
    found = _xcode(words)
    if found:
        return found
    name, rest = name_of(words[0]), words[1:]
    if name == "py.test":
        name = "pytest"
    if name in ("go", "cargo", "swift"):
        if rest[:1] != ["test"]:
            return None
        rest = rest[1:]
    elif name == "vitest" and rest[:1] in (["run"], ["watch"], ["dev"]):
        rest = rest[1:]
    elif name == "unittest" and rest[:1] == ["discover"]:
        rest = rest[1:]
    runner = RUNNERS.get(name)
    if runner is None:
        return None
    picked, weak = set(), set()
    i = 0
    while i < len(rest):
        word = rest[i]
        i += 1
        if word == "--" or word == "-":
            continue
        if not word.startswith("-"):
            picked.add(_test_name(name, word))
            continue
        if name == "go" and word.startswith("--"):
            word = word[1:]
        flag, eq, value = word.partition("=")
        known = runner.picks | runner.weak | runner.takes
        if name != "go" and not eq and re.match(r"-[A-Za-z].", word) and flag not in known and word[:2] in known:
            flag, eq, value = word[:2], "=", word[2:]  # `-kname`, `-n4`
        if flag in runner.bare:
            picked.add(flag)
        elif flag in known:
            if not eq:
                value = rest[i] if i < len(rest) else ""
                i += 1
            if flag in runner.picks:
                picked.add(f"{flag} {value}")
            elif flag in runner.weak:
                weak.add(f"{flag} {value}")
    return (name, *sorted(picked or weak))


def _test_name(runner: str, word: str) -> str:
    word = _path(word)
    if runner == "unittest" and word.endswith(".py"):
        return word[:-3].replace("/", ".")
    return word

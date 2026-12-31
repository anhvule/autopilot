"""The adapter protocol: every hook the core may call on a stack adapter, named once (ADR 0001).

An adapter module ends with `ADAPTER = Adapter(name=…, detect=…, …)` and gives only the hooks it has. The default
of each other hook is what the core does without it, so no caller has to ask whether a hook is there. A hook name
that is not declared here fails as the adapter loads.

This module imports no harness code, so an adapter and the core can both use it. These are named tuples and not
dataclasses: `dataclasses` loads `inspect`, which would cost every guarded call several milliseconds.
"""
from __future__ import annotations

import contextlib
from collections.abc import Callable, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any, ContextManager, NamedTuple


class Gate(NamedTuple):
    """One of an adapter's done gates. The run's own `done` asks every one; `again`, `attest` and `stays` say what
    the Verifier does with it, and a gate sets exactly one of them (ADR 0007).
    """
    name: str
    done: Callable  # (run) -> problems
    again: Callable | None = None   # (candidate, evidence) -> problems, or None when it does not apply to this PR
    look: Callable | None = None    # (candidate, start) -> what `again` needs from a running tree, the head's and the base's
    attest: Callable | None = None  # (claimed run, evidence) -> the same as `again`, for a record only the run has
    stays: str = ""                 # why it is about the run's own machine, so it means nothing once the run is over


class Slot(NamedTuple):
    """A placeholder in a command, such as `{port}`, and where a run keeps its value."""
    token: str
    key: str             # the state key that holds the value
    how: str             # the command that sets it, for the refusal when it is empty
    port: bool = True    # the value is a port on localhost, given by a server the Verifier can start
    trial: bool = True   # `doctor --full` does not run a test command that still holds it


class Call(NamedTuple):
    """One tool call, as the guard saw it."""
    tool: str
    inp: dict
    cwd: str
    main: Path | None  # the main checkout of the harness repo the call is made in, if it is one
    config: dict       # that repo's config, or {}
    event: dict        # the whole hook event


class GuardRules(NamedTuple):
    """What an adapter adds to the guard. The guard asks every adapter about every call in a harness repo or outside
    one, so a rule says itself where it holds. A problem is the refusal the run reads, or ''.
    """
    tool: Callable[[Call], str] = lambda call: ""            # any call, before the secret rules
    shell: Callable[[Call], str] = lambda call: ""           # a Bash call in a harness repo
    edit: Callable[[Call, str], str] = lambda call, path: ""  # a write to this path in a harness repo
    reads_secret_itself: Callable[[Call], bool] = lambda call: False  # this Bash call may name a secret file
    calls_out: Callable[[list[str]], str] = lambda words: ""  # what of production this command reaches in phase 0
    after: Callable[[Call], None] = lambda call: None        # a tool has answered (PostToolUse)


# The rest are optional. A hook takes no handle to the core: it imports `core` itself.
class Adapter(NamedTuple):
    name: str
    detect: Callable[[Path], dict]                    # (repo) -> suggested [commands], with `stack` and `runner`
    count_tests: Callable[[str, str], int]            # (regex, output) -> tests that ran

    # Bootstrap and doctor
    markers: Callable[[Path, list[str]], list[str]] | None = None  # (repo, tracked files) -> why this adapter may fit
    probe_suggestion: Mapping[str, str] = MappingProxyType({})  # probe name -> a command to offer the owner
    bootstrap_worktree_copy: Callable[[Path], list[str]] = lambda main: []  # untracked files every worktree needs
    seal_secret_excludes: Callable[[Path], None] = lambda main: None
    doctor_checks: Callable[[Path, dict], list] = lambda main, cfg: []  # (repo, config) -> [(name, () -> problem)]
    trial: Callable[[dict, Path, str], ContextManager[dict]] = (  # (config, repo, commands) -> Slot token -> value,
        lambda cfg, main, commands: contextlib.nullcontext({}))   # held for doctor's round trip. core.Fail says why not
    ci_runner: str = "ubuntu-latest"
    excludes: tuple[str, ...] = ()                    # paths the adapter writes and git must not see

    # The command line and the run
    register: Callable[[Any], None] = lambda sub: None  # adds `harness <name> …`
    owned_keys: tuple[tuple[tuple[str, ...], str], ...] = ()  # ((key patterns), command); `*` ends a prefix
    slots: tuple[Slot, ...] = ()
    init_notes: Callable[[Any], list[str]] = lambda r: []
    cleanup: Callable[[Any], list[str]] = lambda r: []
    session_end: Callable[[Path, str], list[str]] | None = None  # (repo, session id) -> lines to print
    fingerprint_extra: Callable[[Any], str] = lambda r: ""  # what identifies a build beyond its tree

    # Checks and Proofs
    failure_class: Callable[[str, str, Any], str | None] = lambda step, output, run: None
    failed_tests: Callable[[str], list[str]] | None = None  # None: the shared runner patterns in `flaky`
    selected_tests: Callable[[list[str]], tuple | None] = lambda words: None  # what a Proof command selects
    test_notes: Callable[[str], list[str]] = lambda output: []  # lines `checks` prints under the test result
    claimed_sim_problem: Callable[[Any], str] = lambda r: ""
    recorded_crash: Callable[[Any], dict] = lambda r: {}  # what a script saw of an Incident's crash on the deployed ref:
    # `why` it is not shown ('' when it is), what the script `said`, the `sha`, its `log` and the `recording`
    redact: Callable[[str, Any], str] | None = None   # (text, run) -> the text that may be kept
    secret_values: Callable[[Any], list[str]] = lambda r: []  # secrets this adapter's config names
    gates: tuple[Gate, ...] = ()
    gate_files: Mapping[str, str] = MappingProxyType({})  # a file in the run folder that `gates` read and only the harness
    # writes -> what writes it, with `{key}` for the run. The guard keeps every adapter's in every harness repo
    guard: GuardRules = GuardRules()

    # The Verifier's own servers
    serves: Callable[[dict, str], bool] = lambda config, method: False
    server: Callable[[Any, str], ContextManager] = lambda r, method: contextlib.nullcontext()
    check_method: Callable[[Any], str] = lambda r: ""  # which server a check command's slots mean, as a Proof method

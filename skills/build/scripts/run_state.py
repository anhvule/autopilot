"""A run's state: `task/<T>/state.yaml`, read and written through one typed object.

The file is flat text, one `key: value` a line, and stays that way. `State` names every key once, with what its
text means and the command that owns it:

    state.unattended              True or False
    state.size_counted            a number
    state.lane                    text, '' when the file has no such key
    state.fail("TEST_FAIL")       one key of a family, here `fail_TEST_FAIL`
    State.lane, State.fail("X")   the key itself: for `must`, `saved` and `in`, and `.name` to write it

A key nobody declared is an AttributeError, not a silent ''.
"""
from __future__ import annotations


class Text:
    """A key of the state file. `owner` is the command that may change it; without one, a run may use `state --set`."""

    def __init__(self, owner: str = "", name: str = ""):
        self.owner, self.name = owner, name

    def __set_name__(self, _cls, name: str) -> None:
        self.name = name

    def __get__(self, state, _cls=None):
        return self if state is None else self.read(state.text.get(self.name, ""))

    def read(self, text: str) -> str:
        return text

    def write(self, value) -> str:
        return "" if value is None else str(value)


class Flag(Text):
    """True or False. `yes` and `no` are how the file has always spelled this one."""

    def __init__(self, owner: str = "", yes: str = "true", no: str = "false"):
        super().__init__(owner)
        self.yes, self.no = yes, no

    def read(self, text: str) -> bool:
        return text == self.yes

    def write(self, value) -> str:
        if isinstance(value, bool):
            return self.yes if value else self.no
        raise TypeError(f"{self.name} is True or False, not {value!r}")


class Number(Text):
    """A whole number, 0 when empty. Text that is no number raises, unless `lenient` reads it as 0."""

    def __init__(self, owner: str = "", lenient: bool = False):
        super().__init__(owner)
        self.lenient = lenient

    def read(self, text: str) -> int:
        if self.lenient and not text.isdigit():
            return 0
        return int(text or 0)


class Names(Text):
    """A list, with commas in between."""

    def read(self, text: str) -> list[str]:
        return [name for name in text.split(",") if name]

    def write(self, value) -> str:
        if isinstance(value, str):
            raise TypeError(f"{self.name} is a list, not {value!r}")
        return ",".join(value)


class Family:
    """Keys that share a start, such as `known_red_<check>`. On a state it reads one, on the class it names one."""

    def __init__(self, start: str, owner: str = "", kind: type[Text] = Text, **options):
        self.start, self.owner, self.kind, self.options = start, owner, kind, options

    def key(self, rest: str) -> Text:
        key = self.kind(self.owner, **self.options)
        key.name = self.start + rest
        return key

    def __get__(self, state, _cls=None):
        if state is None:
            return self.key
        return lambda rest: self.key(rest).__get__(state)


INIT, DONE, VERIFY = "harness init <T>", "harness done <T>", "harness verify <T>"
LANE, REVIEW, WAIT = "harness lane <T>", "harness review <T> record", "harness wait <T> owner|clear"
GATE, PROBE, RISK = "harness owner <T> go|redirect|stop", "harness probe <T>", "harness risk <T>"
PORT, CHECKS, SYNC = "harness forward-port <T>", "harness checks <T>", "harness sync <T>"


class State:
    # the run, as `init` made it
    ticket = Text(INIT)
    kind = Text(INIT)
    started = Text(INIT)
    harness_version = Text(INIT)
    worktree = Text(INIT)
    branch = Text(INIT)
    contract = Text(INIT)
    hub_slug = Text(INIT)
    unattended = Flag()
    no_reality_check = Flag(INIT)
    base = Text(INIT)
    base_sha = Text(INIT)
    base_kind = Text(INIT)
    main_base_sha = Text(INIT)
    base_was = Names(SYNC)  # the bases before each `sync`: a review chain may start at one
    sync_base = Text(SYNC)  # the base a merge in progress brings in, until the run has committed it
    sync_merges = Names(SYNC)  # the merge commits `sync` made with no conflict: reviewing one is no Review round
    deployed_sha = Text(INIT)
    deployed_ref = Text(INIT)
    release_branch = Text(INIT)
    # where it stands
    status = Text(DONE)
    claimed = Text(DONE)
    closed_verdict = Text(DONE)
    delivered = Text(VERIFY)
    pr = Text("harness pr <T>")
    waiting = Text(WAIT)
    waiting_reason = Text(WAIT)
    waiting_since = Text(WAIT)
    waiting_cap = Names(WAIT)  # the Failure classes at their Retry cap
    # Lane and reviews
    lane = Text(LANE)
    lane_reason = Text(LANE)
    lane_touches = Names(LANE)
    review_extra = Flag("harness owner <T> another-round", yes="1", no="")
    review_returns = Number(VERIFY, lenient=True)
    review_returned = Text(VERIFY)
    review_returned_at = Text(VERIFY)
    review_cap_head = Text(REVIEW)
    review_cap_round = Text(REVIEW)
    review_cap_by = Text(REVIEW)
    review_reset_n = Number(REVIEW, lenient=True)  # how many reviews an owner `fix` left behind
    # the Diagnosis
    gate = Text(GATE)
    gate_read = Text(GATE)
    verdict = Text(GATE)
    reproduction = Text(GATE)
    probe_calls = Number(PROBE)
    probe_tokens = Number(PROBE)
    probe_cap = Text(PROBE)  # why the Probes ended, '' while they go on
    escape_run = Text("harness owner <T> go")
    forward_port_worktree = Text(PORT)
    forward_port_branch = Text(PORT)
    forward_port_base_sha = Text(PORT)
    forward_port_picked = Text(PORT)
    forward_port_conflict = Text(PORT)
    forward_port_conflict_at = Text(PORT)
    forward_port_pr = Text(PORT)
    forward_port_choice = Text(PORT)  # what the owner chose: `nothing` to port, or `bring` it
    # checks and Proofs
    fail = Family("fail_", CHECKS, Number, lenient=True)
    fail_step = Family("fail_step_", CHECKS)  # the class a step last failed as
    fail_free = Family("fail_free_", CHECKS)  # its free retry: pending, then used
    known_red = Family("known_red_", "harness checks <T> --baseline")
    blocked = Family("blocked_", "harness checks <T> --retry-blocked")
    blocked_item = Family("blocked_item_", "harness prove <T> <item> --cmd … --retry-blocked")
    # Review depth
    undo = Text(RISK)
    sensitive_paths = Text(RISK)
    size_added = Number(RISK)
    size_removed = Number(RISK)
    size_files = Number(RISK)
    size_counted = Number(RISK)
    size_rules = Text(RISK)
    # what an adapter started or claimed for this run. An adapter's own `owned_keys` says which of these it owns.
    api_port = Text()
    api_inspector = Text()
    api_pid = Text()
    sim_udid = Text()
    sim_name = Text()
    mock_pid = Text()
    mock_port = Text()
    mock_scenario = Text()
    tx_armed = Text()
    tx_armed_at = Text()
    tx_account = Text()

    def __init__(self, text: dict[str, str] | None = None):
        self.text = dict(text or {})

    @classmethod
    def of(cls, **values) -> "State":
        return cls().update(**values)

    def __bool__(self) -> bool:
        return bool(self.text)

    def __contains__(self, key: Text) -> bool:
        return key.name in self.text

    def update(self, **values) -> "State":
        for name, value in values.items():
            self.text[name] = KEYS.get(name, PLAIN).write(value)
        return self

    def put(self, texts: dict[str, str]) -> "State":
        """Text as somebody typed it, for `state --set`. The key may be one nobody declared."""
        self.text.update(texts)
        return self

    def saved(self, key: Text | str, default=""):
        """The key's text as the file has it. `default` stands for a file without the key, not for an empty one.

        A plain name is for a key only known as the program runs: an adapter's Slot, or what `state --get` asks.
        """
        return self.text.get(key if isinstance(key, str) else key.name, default)

    def must(self, key: Text) -> str:
        """The key's text. A file without the key is broken, and raises."""
        return self.text[key.name]


PLAIN = Text()
KEYS: dict[str, Text] = {name: key for name, key in vars(State).items() if isinstance(key, Text)}

# Any other key with one of these starts is owned too: one from an older version, or of a family above.
OWNED_STARTS = tuple(sorted((
    *((family.start, family.owner) for family in vars(State).values() if isinstance(family, Family)),
    ("deployed_", INIT), ("lane_", LANE), ("review_", REVIEW), ("review_return", VERIFY), ("waiting_", WAIT),
    ("probe_", PROBE), ("forward_port_", PORT), ("size_", RISK),
), key=lambda row: -len(row[0])))


def owner(name: str) -> str:
    """The command that owns this key, or '' when a run may set it."""
    if name in KEYS and KEYS[name].owner:
        return KEYS[name].owner
    return next((command for start, command in OWNED_STARTS if name.startswith(start)), "")

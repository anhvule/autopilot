"""Stack adapters, by the name `[adapter] name` in a repo's config uses.

To add one: put its module in this folder, end it with `ADAPTER = Adapter(…)` (see `protocol.py`), and add its line to
`REGISTRY`. Nothing else in the harness names an adapter. A repo's config can only pick a name listed here: the guard
loads these modules, so where they come from is never a run's choice (ADR 0001).
"""
from __future__ import annotations

import importlib

from adapters.protocol import Adapter

REGISTRY = {
    "generic": "adapters.generic",
    "ios": "adapters.ios",
    "api": "adapters.api",
}


def load(name: str) -> Adapter:
    """The adapter. Whatever stops its module from loading is raised as it is."""
    adapter = importlib.import_module(REGISTRY[name]).ADAPTER
    if not isinstance(adapter, Adapter) or adapter.name != name:
        raise TypeError(f"{REGISTRY[name]}.ADAPTER is not the adapter named {name}")
    return adapter


def load_all() -> tuple[Adapter, ...]:
    return tuple(load(name) for name in REGISTRY)

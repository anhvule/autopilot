"""The one tracker client: Linear's GraphQL API. Autopilot and Tower each add the queries they need."""
from __future__ import annotations

import json
import os
import urllib.request

import keychain


class Linear:
    """Minimal GraphQL client. Autopilot has run on it against live Linear; try a new query on a scratch ticket first."""
    URL = "https://api.linear.app/graphql"

    def __init__(self, token: str | None = None, service: str = "harness-linear"):
        self.key = token or os.environ.get("LINEAR_API_KEY") or keychain.secret(service)

    def q(self, query: str, variables: dict | None = None) -> dict:
        req = urllib.request.Request(self.URL, json.dumps({"query": query, "variables": variables or {}}).encode(),
                                     {"Authorization": self.key, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            body = json.load(r)
        if body.get("errors"):
            raise RuntimeError(body["errors"][0]["message"])
        return body["data"]

"""The tracker clients: Linear's GraphQL API and Jira's REST API. Autopilot and Tower each add the queries they need."""
from __future__ import annotations

import base64
import http.client
import json
import os
import urllib.error
import urllib.parse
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


class Jira:
    """Minimal client for Jira Cloud's REST API v3. Only tried on a stand-in so far, never on live Jira."""
    TOKEN, SERVICE = "HARNESS_JIRA_TOKEN", "harness-jira"  # the harness's own, never the entry of another program

    def __init__(self, settings: dict, token: str | None = None):
        """`settings` is the `[jira]` table of Autopilot's config: the site, and the email of the token's account."""
        settings = settings if isinstance(settings, dict) else {}
        self.site = str(settings.get("site") or "").strip().removeprefix("https://").rstrip("/")
        self.email = str(settings.get("email") or "").strip()
        self.token = token or os.environ.get(self.TOKEN) or keychain.secret(self.SERVICE)

    def get(self, *path: str, **query) -> dict | None:
        """What Jira has at this path, or None when there is no such thing. Any other failure is a RuntimeError."""
        found = self.ask(path, query)
        if found is not None and not isinstance(found, dict):
            raise RuntimeError(f"Jira at {self.site} gave JSON that is no object")
        return found

    def post(self, body: dict, *path: str) -> None:
        """A write that Jira answers with nothing. Any other answer is a RuntimeError."""
        self.ask(path, {}, body)

    def ask(self, path: tuple[str, ...], query: dict, body: dict | None = None):
        for value, name in ((self.site, "[jira] site in config.toml"), (self.email, "[jira] email in config.toml"),
                            (self.token, f"an API token, in {self.TOKEN} or the Keychain entry {self.SERVICE}")):
            if not value:
                raise RuntimeError(f"Jira cannot be read without {name}")
        url = f"https://{self.site}/rest/api/3/" + "/".join(urllib.parse.quote(part, safe="") for part in path)
        login = base64.b64encode(f"{self.email}:{self.token}".encode()).decode()
        headers = {"Authorization": f"Basic {login}", "Accept": "application/json"}
        try:
            if body is None:
                req = urllib.request.Request(f"{url}?{urllib.parse.urlencode(query)}", headers=headers)
            else:
                req = urllib.request.Request(url, json.dumps(body).encode(), {**headers, "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                if body is None:
                    return json.load(r)
                if r.status != 204:  # as after a redirect, which drops what was sent
                    raise RuntimeError(f"Jira at {self.site} did not confirm the change")
                return None
        except urllib.error.HTTPError as e:
            # Jira reads an issue for nobody in particular too, so a refused token can look like an issue that is not there.
            if "AUTHENTICAT" in (e.headers.get("X-Seraph-LoginReason") or ""):
                raise RuntimeError(f"Jira refused the login of {self.email}") from None
            if e.code == 404 and body is None:
                return None
            raise RuntimeError(f"Jira said {e.code}: {self.said(e)}") from None
        except ValueError:
            raise RuntimeError(f"Jira at {self.site} gave an answer that is no JSON") from None
        except (OSError, http.client.HTTPException) as e:
            raise RuntimeError(f"Jira cannot be reached at {self.site}: {e}") from None

    @staticmethod
    def said(e: urllib.error.HTTPError) -> str:
        try:
            raw = e.read().decode(errors="replace")
        except (OSError, http.client.HTTPException):
            return str(e.reason)
        try:
            body = json.loads(raw)
            return " ".join([*body.get("errorMessages", []), *map(str, body.get("errors", {}).values())]) or str(e.reason)
        except (ValueError, AttributeError, TypeError):
            return " ".join(raw.split())[:200] or str(e.reason)

"""A stand-in for Jira Cloud's REST API v3, in the shapes Atlassian documents. It answers `urlopen`, so no request leaves.

A field the client does not ask for is not in the answer, and a changelog comes oldest first, 100 entries to a page.
"""
import base64
import io
import json
import re
import urllib.error
from urllib.parse import parse_qs, urlsplit

SITE, EMAIL, TOKEN = "acme.atlassian.net", "owner@example.com", "jira-secret-token"
LOGIN = "Basic " + base64.b64encode(f"{EMAIL}:{TOKEN}".encode()).decode()
CATEGORIES = {"new": "To Do", "indeterminate": "In Progress", "done": "Done", "undefined": "No Category"}


def user(name):
    return name and {"accountId": name, "accountType": "atlassian", "active": True, "displayName": name.title()}


def status(category, name=None):
    return {"id": "1", "name": name or CATEGORIES[category], "statusCategory": {"id": 2, "key": category, "name": CATEGORIES[category]}}


def link(key, category="new", inward="is blocked by", end="inwardIssue"):
    """A link as the issue at its other end shows it: `inwardIssue` goes with the `inward` words."""
    return {"id": "10001", "type": {"id": "10000", "name": "Blocks", "inward": inward, "outward": "blocks"},
            end: {"id": "10004", "key": key, "fields": {"summary": "Other", "status": status(category)}}}


def change(at, who, field="description", **item):
    """One changelog entry. `who` None is a change with no author, as of a deleted account."""
    entry = {"id": "1", "created": at, "items": [
        {"field": field, "fieldtype": "jira", "fieldId": field, "from": None, "fromString": "a", "to": None, "toString": "b", **item}]}
    return {**entry, "author": user(who)} if who else entry


def move(number, category, name=None):
    """A transition an issue's workflow offers."""
    return {"id": number, "name": "Go", "to": status(category, name), "hasScreen": False, "isAvailable": True}


class Answer(io.BytesIO):
    status = 200


# the document tree of a description
def node(kind, *content, **attrs):
    return {"type": kind, **({"attrs": attrs} if attrs else {}), **({"content": list(content)} if content else {})}


def text(words, *marks):
    return {"type": "text", "text": words, **({"marks": [m if isinstance(m, dict) else {"type": m} for m in marks]} if marks else {})}


def para(*inline): return node("paragraph", *(text(i) if isinstance(i, str) else i for i in inline))
def heading(level, words): return node("heading", text(words), level=level)
def items(kind, *entries, **attrs): return node(kind, *(node("listItem", *e) for e in entries), **attrs)
def row(kind, *cells): return node("tableRow", *(node(kind, c if isinstance(c, dict) else para(c)) for c in cells))
def doc(*blocks): return {"type": "doc", "version": 1, "content": list(blocks)}


class FakeJira:
    PAGE = 100

    def __init__(self):
        self.issues, self.changes, self.asked = {}, {}, []
        self.moves = [move("11", "new"), move("21", "indeterminate"), move("31", "indeterminate", "In Review"), move("41", "done")]
        self.moved = []    # each move that was made: (issue, transition)
        self.indexed = {}  # what the search still has for an issue that changed: it can be behind
        self.fails = None    # what a request raises
        self.answers = None  # (code, body, headers) for every request instead of the real answer
        self.after_issue = None  # called when an issue was read, before its changelog is

    def add(self, key, *changes, **fields):
        self.issues[key] = {"summary": "Add a greeting", "description": None, "status": status("new"), "assignee": user("me"),
                            "creator": user("me"), "created": "2026-12-01T09:00:00.000+0000", "issuelinks": [],
                            "project": {"id": "10000", "key": key.split("-")[0], "name": "Example"}, **fields}
        self.changes[key] = list(changes)

    def urlopen(self, req, timeout=None):
        url = urlsplit(req.full_url)
        query = {name: values[0] for name, values in parse_qs(url.query).items()}
        self.asked.append((url.path, query))
        assert timeout, "a request with no timeout can hang a pass"
        assert (url.scheme, url.netloc) == ("https", SITE), req.full_url
        if self.fails:
            raise self.fails
        if self.answers:
            return self.answer(req, *self.answers)
        if req.get_header("Authorization") != LOGIN:
            return self.answer(req, 401, "Client must be authenticated to access this resource.")
        if url.path == "/rest/api/3/search/jql":
            return self.answer(req, 200, self.search(query))
        found = re.fullmatch(r"/rest/api/3/issue/([^/]+)(/changelog|/transitions)?", url.path)
        key = found and found[1].upper()
        if key not in self.issues:
            return self.answer(req, 404, {"errorMessages": ["Issue does not exist or you do not have permission to see it."], "errors": {}})
        if found[2] == "/transitions":
            assert (req.get_method(), req.get_header("Content-type")) == ("POST", "application/json")
            number = json.loads(req.data)["transition"]["id"]
            to = next((m["to"] for m in self.moves if m["id"] == number), None)
            if not to:
                return self.answer(req, 400, {"errorMessages": ["It is not on the workflow."], "errors": {}})
            self.moved.append((key, number))
            self.issues[key]["status"] = to
            return self.answer(req, 204, "")
        assert req.get_method() == "GET", req.full_url
        if found[2]:
            start, size = int(query.get("startAt", 0)), min(int(query.get("maxResults", self.PAGE)), self.PAGE)
            every = self.changes[key]
            return self.answer(req, 200, {"startAt": start, "maxResults": size, "total": len(every),
                                          "isLast": start + size >= len(every), "values": every[start:start + size]})
        fields = {name: value for name, value in self.issues[key].items() if name in query["fields"].split(",")}
        body = {"id": "10002", "key": key, "fields": json.loads(json.dumps(fields)),
                **({"transitions": list(self.moves)} if query.get("expand") == "transitions" else {})}
        if self.after_issue:
            self.after_issue()
        return self.answer(req, 200, body)

    def search(self, query):
        """The one search the Autopilot makes. It lists what the index has, which may be older than the issue."""
        asked = re.fullmatch(r'assignee = "([^"]+)" AND statusCategory in \("To Do", "In Progress"\) ORDER BY created ASC', query["jql"])
        assert asked, query["jql"]
        every = [(key, {**fields, **self.indexed.get(key, {})}) for key, fields in self.issues.items()]
        every = [(key, f) for key, f in sorted(every, key=lambda issue: issue[1]["created"])
                 if (f["assignee"] or {}).get("accountId") == asked[1] and f["status"]["statusCategory"]["key"] in ("new", "indeterminate")]
        start, size = int(query.get("nextPageToken", 0)), min(int(query["maxResults"]), self.PAGE)
        last = start + size >= len(every)
        return {"isLast": last, **({} if last else {"nextPageToken": str(start + size)}), "issues": [
            {"id": "10002", "key": key, "fields": {name: f[name] for name in query["fields"].split(",")}}
            for key, f in every[start:start + size]]}

    def answer(self, req, code, body, headers=None):
        raw = Answer((body if isinstance(body, str) else json.dumps(body)).encode())
        if code >= 400:
            raise urllib.error.HTTPError(req.full_url, code, "Refused", headers or {}, raw)
        raw.status = code
        return raw

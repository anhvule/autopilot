"""The HTTP calls an `api` Proof's command makes, seen from outside the command.

While the command runs, a relay listens on a local port. `{port}` in the command, and a literal
`localhost:<the run's port>`, point at the relay, which passes each request to the run's server.
The relay is also the command's HTTP proxy, which covers a client given another address. Requests
and answers go through byte for byte, except that each connection carries one request.

Only the method, the address and the status are kept: never a header, a query or a body.
"""
from __future__ import annotations

import base64
import contextlib
import re
import select
import socket
import threading
import urllib.parse
import urllib.request

import core

LOCAL = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
HEAD_LIMIT = 256 * 1024
TIMEOUT_S = 60
_STATUS = re.compile(rb"HTTP/\d(?:\.\d)? (\d{3})[^\r\n]*\r?\n")


def _is_local(host: str) -> bool:
    return host in LOCAL or host.startswith("127.") or host.endswith(".localhost")


def _dial(host: str, port: int) -> socket.socket:
    # A dev server may listen on only one of the two loopback families.
    hosts = ("127.0.0.1", "::1") if host in ("localhost", "0.0.0.0") else (host,)
    for i, name in enumerate(hosts):
        try:
            return socket.create_connection((name, port), timeout=TIMEOUT_S)
        except OSError:
            if i == len(hosts) - 1:
                raise
    raise OSError("no address")


class Recorder:
    """Relays requests and keeps one row for each that was answered."""

    def __init__(self, server_port: int = 0):
        self.server_port = server_port
        self.calls: list[dict] = []
        self._lock = threading.Lock()
        self._proxies = urllib.request.getproxies()  # the caller's own, for calls that leave the machine
        self._listener = socket.create_server(("127.0.0.1", 0), backlog=128)
        self.port = self._listener.getsockname()[1]
        self._open: set[socket.socket] = set()
        self._thread = threading.Thread(target=self._accept, daemon=True)
        self._thread.start()

    def env(self) -> dict[str, str | None]:
        """What the command's environment gains. None removes a name."""
        here = f"http://127.0.0.1:{self.port}"
        return {"http_proxy": here, "https_proxy": here, "HTTP_PROXY": here, "HTTPS_PROXY": here,
                "no_proxy": None, "NO_PROXY": None, "NODE_USE_ENV_PROXY": "1"}

    def aim(self, cmd: str) -> str:
        """Point `{port}`, and the server's own address when it is written out, at this relay."""
        if not self.server_port:
            return cmd
        cmd = cmd.replace("{port}", str(self.port))
        return re.sub(rf"(?i)\b(localhost|127\.0\.0\.1):{self.server_port}(?!\d)", rf"\1:{self.port}", cmd)

    def close(self) -> None:
        # shutdown wakes a blocked accept; close alone does not on Linux.
        with contextlib.suppress(OSError):
            self._listener.shutdown(socket.SHUT_RDWR)
        self._listener.close()
        with self._lock:
            left = list(self._open)
        for sock in left:
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
        self._thread.join(timeout=5)

    def _accept(self) -> None:
        while True:
            try:
                client, _ = self._listener.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(client,), daemon=True).start()

    def _serve(self, client: socket.socket) -> None:
        with self._lock:
            self._open.add(client)
        try:
            client.settimeout(TIMEOUT_S)
            self._relay(client)
        except (OSError, ValueError):
            pass  # an unanswered request is no call; the command sees the closed connection
        finally:
            with self._lock:
                self._open.discard(client)
            client.close()

    def _relay(self, client: socket.socket) -> None:
        head, rest = _read_head(client)
        if not head:
            return
        lines = head.split(b"\r\n")
        method, target, version = lines[0].decode("latin-1").split(" ", 2)
        tunnel = method == "CONNECT"
        if tunnel:
            url = urllib.parse.urlsplit(f"//{target}")
            host, port, path = url.hostname or "", url.port or 443, ""
        elif "://" in target:
            url = urllib.parse.urlsplit(target)
            host, port, path = url.hostname or "", url.port or 80, url.path or "/"
            if host in LOCAL and port == self.port:
                port = self.server_port
        else:
            url = urllib.parse.urlsplit(target)
            host, port, path = "127.0.0.1", self.server_port, url.path or "/"
        if not host or not port:
            client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            return
        call = {"method": method, "url": f"{host}:{port}{path}"}
        scheme = "https" if tunnel else "http"
        proxy = "" if _is_local(host) or urllib.request.proxy_bypass(host) else self._proxies.get(scheme, "")
        try:
            server, added = _through(proxy) if proxy else (_dial(host, port), [])
        except OSError:
            client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            return
        with server:
            if tunnel and not proxy:
                client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                self._keep({**call, "status": 200})
                if rest:
                    server.sendall(rest)
                _pump(client, server)
                return
            if not proxy:
                asked = target if "://" not in target else urllib.parse.urlunsplit(("", "", path, url.query, ""))
                lines[0] = f"{method} {asked} {version}".encode("latin-1")
            server.sendall(_headers(lines, self.port, port, tunnel, added) + rest)
            _pump(client, server, lambda status: self._keep({**call, "status": status}))

    def _keep(self, call: dict) -> None:
        with self._lock:
            self.calls.append(call)


def _read_head(sock: socket.socket) -> tuple[bytes, bytes]:
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(65536)
        if not chunk or len(data) > HEAD_LIMIT:
            return b"", b""
        data += chunk
    head, _, rest = data.partition(b"\r\n\r\n")
    return head, rest


def _headers(lines: list[bytes], relay: int, port: int, tunnel: bool, added: list[bytes]) -> bytes:
    """The request head: one request for each connection, and the server's own port in `Host`."""
    upgrade = any(line.lower().startswith(b"upgrade:") for line in lines[1:])
    out = [lines[0]]
    for line in lines[1:]:
        name = line.split(b":", 1)[0].strip().lower()
        if name == b"proxy-connection" or (name == b"connection" and not upgrade and not tunnel):
            continue
        if name == b"host":
            line = re.sub(rb":%d\s*$" % relay, b":%d" % port, line)
        out.append(line)
    if not upgrade and not tunnel:
        out.append(b"Connection: close")
    return b"\r\n".join([*out, *added]) + b"\r\n\r\n"


def _through(proxy: str) -> tuple[socket.socket, list[bytes]]:
    """A connection to the caller's own proxy, and the header that signs in to it."""
    url = urllib.parse.urlsplit(proxy if "://" in proxy else f"http://{proxy}")
    sock = _dial(url.hostname or "", url.port or 80)
    if not url.username:
        return sock, []
    user = f"{urllib.parse.unquote(url.username)}:{urllib.parse.unquote(url.password or '')}"
    return sock, [b"Proxy-Authorization: Basic " + base64.b64encode(user.encode())]


def _pump(client: socket.socket, server: socket.socket, on_status=None) -> None:
    """Copy both ways until the server is done. The first final status goes to `on_status`."""
    seen, ends = b"", [client, server]
    client.settimeout(None)
    server.settimeout(None)
    while True:
        ready, _, _ = select.select(ends, [], [])
        for sock in ready:
            chunk = sock.recv(65536)
            if not chunk:
                if sock is server:
                    return
                ends.remove(client)
                with contextlib.suppress(OSError):
                    server.shutdown(socket.SHUT_WR)
                continue
            if sock is server and on_status:
                seen += chunk
                status = _final_status(seen)
                if status or len(seen) > HEAD_LIMIT:
                    if status:
                        on_status(status)
                    on_status = None
            (client if sock is server else server).sendall(chunk)


def _final_status(data: bytes) -> int:
    """The status in an answer so far, past any `100 Continue`. 0 while there is none yet."""
    while m := _STATUS.match(data):
        status = int(m.group(1))
        if status == 101 or status >= 200:
            return status
        _, found, data = data.partition(b"\r\n\r\n")
        if not found:
            break
    return 0


def run(r: core.Run, cmd: str, cwd, log, ad, redact, expand=core.expand) -> tuple[dict, list[dict]]:
    """Run an `api` Proof's command. Returns its result, with the real command, and the calls it made."""
    port = int(r.state().get("api_port") or 0)
    real = expand(cmd, r)
    recorder = Recorder(port)
    try:
        res = core.run_command(expand(recorder.aim(cmd), r), cwd, log, "", ad.count_tests, redact=redact,
                               env=recorder.env())
    finally:
        recorder.close()
    scrub = redact or (lambda text: text)
    calls = [{**call, "url": scrub(call["url"])} for call in recorder.calls]
    return {**res, "cmd": real}, calls


def reached(calls: list[dict], port: str) -> bool:
    """Whether one of the calls was answered by the local server on this port."""
    urls = [urllib.parse.urlsplit(f"//{call['url']}") for call in calls]
    return any(_is_local(url.hostname or "") and str(url.port or "") == str(port) for url in urls)


def problem(calls: list[dict]) -> str:
    """Why these calls prove nothing about the local server, or ""."""
    if any(_is_local(urllib.parse.urlsplit(f"//{call['url']}").hostname or "") for call in calls or []):
        return ""
    seen = f"; it called only {', '.join(sorted({c['url'] for c in calls}))}" if calls else ""
    return ("an [api] proof records the calls its command makes to the local server, and this one made none "
            f"that got an answer{seen}. Call `http://127.0.0.1:{{port}}/…`, or use `harness api probe`")

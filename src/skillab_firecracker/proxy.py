"""Host-side egress proxy: hostname allowlist + secret injection (the guest never holds a real credential).

The guest's HTTP_PROXY points here. Plain-HTTP requests in absolute form ("GET http://api.openai.com/v1/...") are
checked against the allowlist, placeholders in their headers are swapped for the real secrets of that host, and the
request is sent upstream (over HTTPS unless the rule says http). CONNECT tunnels are allowed to allowlisted hosts
without injection. Secret values are scrubbed from responses. Every decision is logged for the run report.
"""

from __future__ import annotations

import http.client
import select
import socket
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .config import Allow, SecretRule

HOP = {"connection", "keep-alive", "proxy-connection", "proxy-authorization", "proxy-authenticate", "te", "trailer",
       "transfer-encoding", "upgrade", "host", "content-length"}


class EgressProxy:
    def __init__(self, bind: str, port: int, allow: list[Allow], secrets: list[SecretRule], timeout: float = 120.0):
        self.allow, self.secrets, self.timeout = list(allow), list(secrets), timeout
        self.log: list[dict] = []
        self._lock = threading.Lock()
        proxy = self

        class Handler(_Handler):
            owner = proxy

        self.server = ThreadingHTTPServer((bind, port), Handler)
        self.server.daemon_threads = True
        self._thread: threading.Thread | None = None

    @property
    def address(self) -> tuple[str, int]:
        return self.server.server_address[:2]

    def start(self) -> EgressProxy:
        self._thread = threading.Thread(target=self.server.serve_forever, name="skillab-fc-proxy", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def __enter__(self) -> EgressProxy:
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()

    def match(self, host: str, port: int | None) -> Allow | None:
        return next((a for a in self.allow if a.matches(host, port)), None)

    def record(self, **entry) -> None:
        with self._lock:
            self.log.append(entry)

    def secret_values(self) -> list[bytes]:
        return [v.encode() for v in (s.resolve() for s in self.secrets) if v]


class _Handler(BaseHTTPRequestHandler):
    owner: EgressProxy
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:  # quiet
        pass

    def _deny(self, host: str, why: str) -> None:
        self.owner.record(method=self.command, host=host, allowed=False, reason=why)
        body = f"skillab-firecracker: egress to {host} denied ({why})\n".encode()
        self.send_response(403)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def do_CONNECT(self) -> None:
        host, _, port_s = self.path.rpartition(":")
        port = int(port_s) if port_s.isdigit() else 443
        rule = self.owner.match(host, port)
        if not rule:
            return self._deny(host, "not on the allowlist")
        target = rule.upstream or f"{host}:{port}"
        th, _, tp = target.rpartition(":")
        try:
            upstream = socket.create_connection((th, int(tp)), timeout=self.owner.timeout)
        except OSError as exc:
            self.owner.record(method="CONNECT", host=host, allowed=True, reason=f"upstream error: {exc}")
            self.send_error(502)
            return
        self.owner.record(method="CONNECT", host=host, allowed=True, reason="tunnel (no injection)")
        self.send_response(200, "Connection established")
        self.end_headers()
        socks = [self.connection, upstream]
        try:
            while True:
                r, _, _ = select.select(socks, [], [], self.owner.timeout)
                if not r:
                    break
                for s in r:
                    data = s.recv(65536)
                    if not data:
                        return
                    (upstream if s is self.connection else self.connection).sendall(data)
        finally:
            upstream.close()
            self.close_connection = True

    def _forward(self) -> None:
        url = urlsplit(self.path)
        if url.scheme != "http" or not url.hostname:
            return self._deny(self.path[:80], "only absolute http:// requests are proxied")
        host, port = url.hostname, url.port
        rule = self.owner.match(host, port)
        if not rule:
            return self._deny(host, "not on the allowlist")
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            return self._deny(host, "chunked request bodies are not supported")
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        headers, injected = {}, 0
        for k, v in self.headers.items():
            if k.lower() in HOP:
                continue
            for s in self.owner.secrets:
                if s.placeholder in v and Allow(s.host).matches(host, port):
                    v = v.replace(s.placeholder, s.resolve())
                    injected += 1
            headers[k] = v
        if rule.upstream:
            uh, _, up = rule.upstream.rpartition(":")
            uport = int(up)
        else:
            uh, uport = host, port or (443 if rule.scheme == "https" else 80)
        headers["Host"] = host if port is None else f"{host}:{port}"
        conn_cls = http.client.HTTPSConnection if rule.scheme == "https" else http.client.HTTPConnection
        kw = {"context": ssl.create_default_context()} if rule.scheme == "https" else {}
        path = url.path or "/"
        if url.query:
            path += "?" + url.query
        try:
            conn = conn_cls(uh, uport, timeout=self.owner.timeout, **kw)
            conn.request(self.command, path, body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
        except OSError as exc:
            self.owner.record(method=self.command, host=host, allowed=True, reason=f"upstream error: {type(exc).__name__}")
            self.send_error(502)
            return
        for sv in self.owner.secret_values():
            data = data.replace(sv, b"[redacted-by-skillab-firecracker]")
        self.owner.record(method=self.command, host=host, allowed=True, status=resp.status, injected=injected)
        self.send_response(resp.status, resp.reason)
        for k, v in resp.getheaders():
            if k.lower() in HOP or any(sv in v.encode() for sv in self.owner.secret_values()):
                continue
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)
        conn.close()

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = _forward

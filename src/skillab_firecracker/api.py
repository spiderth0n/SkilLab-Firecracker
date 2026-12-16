"""Minimal HTTP API (stdlib): GET /health, GET /v1/doctor, POST /v1/run, POST /v1/exec.

Binds to 127.0.0.1 by default. Set SKILLAB_FC_TOKEN to require "Authorization: Bearer <token>".
"""

from __future__ import annotations

import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, actions


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def _send(self, code: int, obj: dict) -> None:
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        token = os.environ.get("SKILLAB_FC_TOKEN")
        if not token:
            return True
        return hmac.compare_digest(self.headers.get("Authorization", ""), f"Bearer {token}")

    def do_GET(self) -> None:
        if self.path == "/health":
            return self._send(200, {"ok": True, "version": __version__})
        if not self._authorized():
            return self._send(401, {"error": "unauthorized"})
        if self.path == "/v1/doctor":
            return self._send(200, actions.do_doctor())
        self._send(404, {"error": "not found", "next_options": ["GET /v1/doctor", "POST /v1/run", "POST /v1/exec"]})

    def do_POST(self) -> None:
        if not self._authorized():
            return self._send(401, {"error": "unauthorized"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            if self.path == "/v1/run":
                return self._send(200, actions.do_run(body["skill"], body["request"], body.get("provider"), body.get("timeout")))
            if self.path == "/v1/exec":
                return self._send(200, actions.do_exec(body["argv"], body.get("allow"), body.get("timeout"),
                                                       body.get("vcpus"), body.get("mem_mib"), body.get("stdin", "")))
        except (KeyError, ValueError) as exc:
            return self._send(400, {"error": f"bad request: {exc}"})
        self._send(404, {"error": "not found"})


def make_server(host: str = "127.0.0.1", port: int = 8791) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), Handler)


def serve(host: str = "127.0.0.1", port: int = 8791) -> None:
    print(f"skillab-firecracker API on http://{host}:{port} (GET /v1/doctor, POST /v1/run, POST /v1/exec)")
    make_server(host, port).serve_forever()

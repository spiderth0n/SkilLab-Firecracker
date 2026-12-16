import http.client
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from skillab_firecracker.config import Allow, SecretRule
from skillab_firecracker.proxy import EgressProxy

SECRET = "sk-real-secret-value-123"
PH = "skillab-sandbox-api_key-0000"


class Upstream(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        auth = self.headers.get("Authorization", "")
        body = json.dumps({"auth_ok": auth == f"Bearer {SECRET}", "echo": auth}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def upstream():
    srv = HTTPServer(("127.0.0.1", 0), Upstream)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()


@pytest.fixture
def proxy(upstream):
    allow = [Allow("api.svc", scheme="http", upstream=f"127.0.0.1:{upstream}"),
             Allow("other.svc", scheme="http", upstream=f"127.0.0.1:{upstream}")]
    p = EgressProxy("127.0.0.1", 0, allow, [SecretRule("api.svc", PH, value=SECRET)]).start()
    yield p
    p.stop()


def get(proxy, url, headers=None):
    c = http.client.HTTPConnection(*proxy.address, timeout=10)
    c.request("GET", url, headers=headers or {})
    r = c.getresponse()
    return r.status, r.read()


def test_injects_secret_for_its_host_and_scrubs_the_echo(proxy):
    status, body = get(proxy, "http://api.svc/v1/x", {"Authorization": f"Bearer {PH}"})
    data = json.loads(body)
    assert status == 200 and data["auth_ok"] is True
    assert SECRET not in body.decode()  # the upstream echoed it; the proxy redacted it
    assert proxy.log[-1]["injected"] == 1


def test_secret_never_sent_to_another_allowed_host(proxy):
    status, body = get(proxy, "http://other.svc/", {"Authorization": f"Bearer {PH}"})
    assert status == 200 and json.loads(body)["auth_ok"] is False


def test_denies_hosts_off_the_allowlist(proxy):
    status, body = get(proxy, "http://evil.example/steal")
    assert status == 403 and b"denied" in body
    assert proxy.log[-1] == {"method": "GET", "host": "evil.example", "allowed": False, "reason": "not on the allowlist"}


def test_denies_origin_form_requests(proxy):
    status, _ = get(proxy, "/relative")
    assert status == 403


def test_connect_denied_off_allowlist(proxy):
    s = socket.create_connection(proxy.address, timeout=10)
    s.sendall(b"CONNECT evil.example:443 HTTP/1.1\r\nHost: evil.example:443\r\n\r\n")
    assert b" 403 " in s.recv(200)
    s.close()

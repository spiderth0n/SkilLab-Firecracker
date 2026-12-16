"""Real microVM boots. Run as root on Linux with /dev/kvm, SKILLAB_FC_KERNEL and SKILLAB_FC_ROOTFS (see CI):

    sudo -E python -m pytest -m kvm tests/integration -v
"""

import json
import os
import platform
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from skillab_firecracker.config import Allow, SandboxSpec, SecretRule
from skillab_firecracker.vm import MicroVM

pytestmark = [
    pytest.mark.kvm,
    pytest.mark.skipif(platform.system() != "Linux" or not os.path.exists("/dev/kvm"), reason="needs Linux with /dev/kvm"),
    pytest.mark.skipif(not (os.environ.get("SKILLAB_FC_KERNEL") and os.environ.get("SKILLAB_FC_ROOTFS")), reason="needs kernel + rootfs"),
    pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() != 0, reason="needs root for tap/nftables"),
]

SECRET = "sk-live-" + os.urandom(12).hex()
PH = "skillab-sandbox-api_key-integration"

GUEST_PROBE = r'''
import json, os, socket, urllib.request, urllib.error
out = {"env": dict(os.environ), "cmdline": open("/proc/cmdline").read()}
try:
    socket.create_connection(("1.1.1.1", 443), timeout=5); out["direct"] = "connected"
except OSError as e:
    out["direct"] = "blocked: " + type(e).__name__
try:
    socket.create_connection(("PROXYHOST", 22), timeout=5); out["host_ssh"] = "connected"
except OSError as e:
    out["host_ssh"] = "blocked: " + type(e).__name__
def get(url, headers=None):
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=20)
        return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()
    except Exception as e:
        return 0, type(e).__name__
out["denied"] = get("http://example.com/")
out["allowed"] = get("http://allowed.test/check", {"Authorization": "Bearer PLACEHOLDER"})
hits = []
for root, dirs, files in os.walk("/"):
    if root.startswith(("/proc", "/sys", "/dev")):
        dirs[:] = []
        continue
    for f in files:
        p = os.path.join(root, f)
        try:
            if os.path.isfile(p) and os.path.getsize(p) < 5_000_000 and b"sk-live-" in open(p, "rb").read():
                hits.append(p)
        except OSError:
            pass
out["fs_hits"] = hits
print(json.dumps(out))
'''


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


def host_has(argv):
    return subprocess.run(argv, capture_output=True).returncode == 0


def test_isolation_egress_secrets_and_teardown(upstream):
    spec = SandboxSpec.from_env(timeout_s=120, allow=[Allow("allowed.test", scheme="http", upstream=f"127.0.0.1:{upstream}")],
                                secrets=[SecretRule("allowed.test", PH, value=SECRET)])
    vm = MicroVM(spec)
    probe = GUEST_PROBE.replace("PLACEHOLDER", PH).replace("PROXYHOST", vm.net.host_ip)
    try:
        vm.create({"argv": ["python3", "-c", probe]})
        res = vm.run()
        disk_hits = [p.name for p in Path(vm.workdir).rglob("*") if p.is_file() and SECRET.encode() in p.read_bytes()]
        pid = vm.proc.pid
        tap, table, workdir = vm.net.tap, vm.net.table, vm.workdir
    finally:
        vm.destroy()
    assert res.ok, (res.error, res.stderr, res.console_tail)
    g = json.loads(res.stdout.strip().splitlines()[-1])
    print(json.dumps({"guest_kernel": res.guest["kernel"], "host_kernel": platform.release(), "direct": g["direct"],
                      "host_ssh": g["host_ssh"], "denied": g["denied"][0], "allowed": g["allowed"], "egress": res.egress}, indent=2))
    # 1. its own kernel
    assert res.guest["kernel"] != platform.release()
    # 2. deny-by-default egress: no direct route, no other host port, proxy denies off-allowlist, allows the allowlist
    assert g["direct"].startswith("blocked") and g["host_ssh"].startswith("blocked")
    assert g["denied"][0] == 403
    assert g["allowed"][0] == 200 and json.loads(g["allowed"][1])["auth_ok"] is True
    # 3. the secret was injected on the host but never entered the guest (env, cmdline, files, disks, output)
    assert SECRET not in json.dumps(g) and g["fs_hits"] == [] and disk_hits == []
    assert SECRET not in res.console_tail and SECRET not in res.stdout
    # 4. destroyed: process gone, tap gone, firewall table gone, work dir gone
    assert not os.path.exists(f"/proc/{pid}")
    assert not host_has(["ip", "link", "show", tap]) and not host_has(["nft", "list", "table", "inet", table])
    assert not Path(workdir).exists()
    assert vm.state() == {"vmm_running": False, "workdir_exists": False, "network_up": False, "proxy_running": False}


def test_timeout_destroys_vm():
    spec = SandboxSpec.from_env(timeout_s=25)
    vm = MicroVM(spec)
    with vm:
        vm.create({"argv": ["sleep", "600"]})
        res = vm.run()
    assert res.timed_out and not vm.state()["vmm_running"] and not host_has(["ip", "link", "show", vm.net.tap])


def test_router_skill_runs_inside_microvm():
    pytest.importorskip("skillab_router")
    from skillab_router import runtimes
    from skillab_router.config import RouterConfig
    from skillab_router.router import Router

    from skillab_firecracker.router_backend import FirecrackerRuntime

    rt = FirecrackerRuntime(SandboxSpec.from_env(timeout_s=120))
    runtimes.register_runtime("firecracker", lambda: rt)
    res = Router(RouterConfig(provider="fake")).route("Create an incident postmortem", clarify=False, runtime="firecracker")
    print(json.dumps({"status": res.status, "skill": (res.skill or {}).get("id"), "sandbox": res.sandbox}, indent=2))
    assert res.status in ("ok", "healed"), (res.notes, rt.last and rt.last.to_dict())
    assert res.sandbox["guest_kernel"] != platform.release()


@pytest.mark.skipif(not os.environ.get("SKILLAB_FC_JAILER"), reason="SKILLAB_FC_JAILER not set")
def test_jailer_boot():
    spec = SandboxSpec.from_env(timeout_s=90)
    vm = MicroVM(spec)
    with vm:
        vm.create({"argv": ["sh", "-c", "uname -r; id -u"]})
        res = vm.run()
    assert res.ok, (res.error, res.console_tail)
    assert res.stdout.split()[0] != platform.release()

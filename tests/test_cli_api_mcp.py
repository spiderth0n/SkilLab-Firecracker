import io
import json
import threading
import urllib.request

from skillab_firecracker import cli, doctor, mcp_server
from skillab_firecracker.api import make_server
from skillab_firecracker.rootfs import INIT_WRAPPER, install_init


def test_doctor_explains_linux_kvm_requirement(monkeypatch, capsys):
    monkeypatch.setattr(doctor.platform, "system", lambda: "Darwin")
    assert cli.main(["doctor"]) == 1
    out = capsys.readouterr().out
    assert "Linux with KVM" in out and "Next options:" in out


def test_doctor_json_on_linux_without_kvm(monkeypatch, capsys):
    monkeypatch.setattr(doctor.platform, "system", lambda: "Linux")
    monkeypatch.setattr(doctor.Path, "exists", lambda self: False)
    cli.main(["doctor", "--json"])
    rows = {r["check"]: r for r in json.loads(capsys.readouterr().out)["checks"]}
    assert rows["/dev/kvm"]["ok"] is False and "virtualization" in rows["/dev/kvm"]["fix"]


def test_mcp_lists_tools():
    out = io.StringIO()
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize"}, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
    mcp_server.serve(io.StringIO("\n".join(json.dumps(m) for m in msgs)), out)
    replies = [json.loads(x) for x in out.getvalue().splitlines()]
    assert {t["name"] for t in replies[1]["result"]["tools"]} == {"doctor", "run_skill", "exec_sandboxed"}


def test_http_health_and_token(monkeypatch):
    monkeypatch.setenv("SKILLAB_FC_TOKEN", "t0k")
    srv = make_server("127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    assert json.load(urllib.request.urlopen(base + "/health"))["ok"] is True
    try:
        urllib.request.urlopen(base + "/v1/doctor")
        raise AssertionError("expected 401")
    except urllib.error.HTTPError as e:
        assert e.code == 401
    req = urllib.request.Request(base + "/v1/doctor", headers={"Authorization": "Bearer t0k"})
    assert "checks" in json.load(urllib.request.urlopen(req))
    srv.shutdown()


def test_install_init(tmp_path):
    install_init(tmp_path)
    assert (tmp_path / "sbin" / "skillab-init").read_text() == INIT_WRAPPER
    assert "SKILLAB-RESULT" in (tmp_path / "sbin" / "skillab-agent.py").read_text()

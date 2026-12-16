import json

from skillab_firecracker.config import SecretRule
from skillab_firecracker.vm import MicroVM, encode_task, parse_console, run_task


def test_run_task_success_and_full_teardown(spec, runner):
    res = run_task(spec, {"argv": ["python3", "-c", "print('hello from guest')"]}, runner, proxy_bind="127.0.0.1")
    assert res.ok, res.error
    assert res.stdout.strip() == "hello from guest" and res.guest["kernel"] == "6.1.0-fake-guest"
    cmds = [" ".join(c) for c in runner.calls]
    assert any(c.startswith("ip tuntap add") for c in cmds) and any(c.startswith("nft delete table") for c in cmds)
    assert any(c.startswith("ip link del") for c in cmds)
    assert list(spec.workdir_base.iterdir()) == []  # work dir removed


def test_timeout_kills_vm_and_tears_down(spec, runner):
    spec.timeout_s = 1.5
    vm = MicroVM(spec, runner, proxy_bind="127.0.0.1")
    with vm:
        vm.create({"argv": ["hang"]})
        res = vm.run()
    assert res.timed_out and not res.ok and "timed out" in res.error
    assert vm.state() == {"vmm_running": False, "workdir_exists": False, "network_up": False, "proxy_running": False}


def test_crash_without_result_still_tears_down(spec, runner):
    res = run_task(spec, {"argv": ["crash"]}, runner, proxy_bind="127.0.0.1")
    assert not res.ok and "no result from the guest" in res.error
    assert any(c[:3] == ["ip", "link", "del"] for c in runner.calls)


def test_failed_network_setup_is_torn_down(spec):
    from tests.conftest import RecordingRunner

    r = RecordingRunner(fail_on="nft -f")
    res = run_task(spec, {"argv": ["true"]}, r, proxy_bind="127.0.0.1")
    assert not res.ok and "CalledProcessError" in res.error
    assert ["ip", "link", "del"] == r.calls[-1][:3]
    assert list(spec.workdir_base.iterdir()) == []


def test_refuses_task_containing_a_secret(spec, runner, monkeypatch):
    monkeypatch.setenv("FAKE_KEY", "super-secret-xyz")
    spec.secrets = [SecretRule("api.svc", "ph", env="FAKE_KEY")]
    res = run_task(spec, {"argv": ["echo", "super-secret-xyz"]}, runner, proxy_bind="127.0.0.1")
    assert not res.ok and "secret" in res.error
    assert runner.calls == []  # nothing was set up


def test_secret_env_never_reaches_guest(spec, runner, monkeypatch):
    monkeypatch.setenv("FAKE_KEY", "super-secret-xyz")
    spec.secrets = [SecretRule("api.svc", "ph", env="FAKE_KEY")]
    res = run_task(spec, {"argv": ["python3", "-c", "import json,sys;print(json.load(open('/dev/stdin')))"], "stdin": "{}"},
                   runner, proxy_bind="127.0.0.1")
    assert "super-secret-xyz" not in json.dumps(res.to_dict())


def test_task_encoding_roundtrip():
    data = encode_task({"argv": ["x"]})
    assert len(data) % 4096 == 0 and json.loads(data.rstrip(b"\0")) == {"argv": ["x"]}
    assert parse_console("noise\n<<<SKILLAB-RESULT eyJhIjogMX0=>>>\n") == {"a": 1}
    assert parse_console("no marker") is None

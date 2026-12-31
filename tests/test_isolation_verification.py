"""Isolation verification suite for SkilLab-Firecracker:
1. Network egress blocked (deny-by-default EgressProxy, no off-allowlist egress, secrets stay on host).
2. Filesystem confinement (read-only task drive + ephemeral per-VM copy cleaned up with zero teardown errors).
3. Resource limits (vCPU, memory MiB, TX bandwidth rate limiter, and hard timeout enforcement).
"""

from __future__ import annotations

import http.client
from dataclasses import replace

from skillab_firecracker.config import Allow, SecretRule
from skillab_firecracker.proxy import EgressProxy
from skillab_firecracker.vm import run_task
from skillab_firecracker.vmm import machine_config


def test_egress_proxy_denies_all_when_allowlist_empty():
    proxy = EgressProxy("127.0.0.1", 0, [], []).start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", proxy.address[1], timeout=5)
        conn.request("GET", "http://evil.example/steal", headers={"Host": "evil.example"})
        r = conn.getresponse()
        assert r.status == 403
    finally:
        proxy.stop()


def test_egress_proxy_blocks_off_allowlist_and_keeps_secret_on_host():
    secret = "sk-fc-host-secret-8888"
    allow = [Allow("allowed.example", scheme="http", upstream="127.0.0.1:1")]
    proxy = EgressProxy("127.0.0.1", 0, allow, [SecretRule("allowed.example", "PH", value=secret)]).start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", proxy.address[1], timeout=5)
        conn.request("GET", "http://evil.example/steal", headers={"Host": "evil.example"})
        r = conn.getresponse()
        body = r.read().decode("utf-8", "replace")
        assert r.status == 403 and secret not in body
    finally:
        proxy.stop()


def test_filesystem_ephemeral_copy_and_cleanup(spec, runner):
    res = run_task(spec, {"argv": ["python3", "-c", "print('confined')"]}, runner=runner, proxy_bind="127.0.0.1")
    assert res.exit_code == 0 and "confined" in res.stdout
    assert res.teardown_errors == []


def test_resource_limits_enforced_in_vm_config_and_timeout(spec, runner, tmp_path):
    limited = replace(spec, vcpus=1, mem_mib=128, timeout_s=1, net_rate_bytes_per_s=500_000)
    cfg = machine_config(limited, "/k", "/r", str(tmp_path / "task.img"), "sfc1", "10.213.0.1", "10.213.0.2")
    assert cfg["machine-config"]["vcpu_count"] == 1
    assert cfg["machine-config"]["mem_size_mib"] == 128
    assert cfg["network-interfaces"][0]["tx_rate_limiter"]["bandwidth"]["size"] == 500_000
    assert cfg["drives"][1]["is_read_only"] is True

    res = run_task(limited, {"argv": ["hang"]}, runner=runner, proxy_bind="127.0.0.1")
    assert res.timed_out is True and res.teardown_errors == []

import pytest

from skillab_firecracker.config import Allow, SandboxSpec
from skillab_firecracker.network import HostNetwork, nft_ruleset, pick_subnet
from skillab_firecracker.vmm import boot_args, machine_config, vmm_argv


def test_allow_parse_and_match():
    a = Allow.parse("*.example.com")
    assert a.matches("api.example.com", 443) and not a.matches("example.org", 443)
    b = Allow.parse("http://localhost:11434")
    assert (b.host, b.port, b.scheme) == ("localhost", 11434, "http")
    assert b.matches("LOCALHOST", 11434) and not b.matches("localhost", 80)


def test_validate_limits_and_images(tmp_path):
    with pytest.raises(ValueError, match="kernel"):
        SandboxSpec().validate()
    with pytest.raises(ValueError, match="vcpus"):
        SandboxSpec(vcpus=0, vmm_cmd=["x"]).validate()
    with pytest.raises(ValueError, match="mem"):
        SandboxSpec(mem_mib=64, vmm_cmd=["x"]).validate()


def test_subnet_is_a_slash_30():
    h, g = pick_subnet(5)
    assert (h, g) == ("10.213.0.21", "10.213.0.22")


def test_nft_ruleset_only_allows_the_proxy():
    rs = nft_ruleset("skillab_fc_ab", "sfcab", "10.213.0.1", 3128)
    assert 'iifname "sfcab" ip daddr 10.213.0.1 tcp dport 3128 accept' in rs
    assert rs.count('iifname "sfcab" drop') == 2  # input + forward
    assert 'oifname "sfcab" drop' in rs


def test_network_setup_and_teardown(runner):
    net = HostNetwork("abcdef123456", "10.213.0.1", "10.213.0.2", 3128, runner)
    net.setup()
    assert runner.calls[0][:4] == ["ip", "tuntap", "add", "dev"] and runner.calls[-1] == ["nft", "-f", "-"]
    net.teardown()
    assert runner.calls[-2:] == [["nft", "delete", "table", "inet", "skillab_fc_abcdef12"], ["ip", "link", "del", "sfcabcdef12"]]
    assert not net.up


def test_resource_limits_in_machine_config():
    spec = SandboxSpec(vcpus=2, mem_mib=256, net_rate_bytes_per_s=1_000_000, vmm_cmd=["x"])
    cfg = machine_config(spec, "/k", "/r", "/t", "sfc1", "10.213.0.1", "10.213.0.2")
    assert cfg["machine-config"] == {"vcpu_count": 2, "mem_size_mib": 256, "smt": False}
    assert cfg["network-interfaces"][0]["tx_rate_limiter"]["bandwidth"]["size"] == 1_000_000
    assert cfg["drives"][1]["is_read_only"] is True
    assert "ip=10.213.0.2::10.213.0.1:255.255.255.252::eth0:off" in boot_args("10.213.0.1", "10.213.0.2")


def test_jailer_argv(tmp_path):
    spec = SandboxSpec(jailer_bin="/usr/bin/jailer", firecracker_bin="/usr/bin/firecracker")
    argv = vmm_argv(spec, "vm1", tmp_path / "vm.json", tmp_path)
    assert argv[0] == "/usr/bin/jailer" and "--uid" in argv and argv[-1] == "vm.json"
    assert vmm_argv(SandboxSpec(), "vm1", tmp_path / "vm.json")[:2] == ["firecracker", "--no-api"]

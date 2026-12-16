"""Per-VM tap device + nftables table. The guest can reach exactly one address: the host proxy port.

Everything else (forwarding to the internet, other host ports, IPv6) is dropped, so egress is deny-by-default and the
proxy's hostname allowlist is the only way out. Teardown removes the table and the tap.
"""

from __future__ import annotations

import ipaddress
import secrets
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass


class Runner:
    """Runs host commands. Tests swap in a recording runner."""

    def __init__(self, sudo: bool = False):
        self.prefix = ["sudo", "-n"] if sudo else []

    def run(self, argv: Sequence[str], stdin: str | None = None, check: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run([*self.prefix, *argv], input=stdin, text=True, capture_output=True, check=check)


def pick_subnet(seed: int | None = None) -> tuple[str, str]:
    """A /30 out of 10.213.0.0/16: (host_ip, guest_ip)."""
    n = seed if seed is not None else secrets.randbelow(16384)
    base = ipaddress.ip_address("10.213.0.0") + (n % 16384) * 4
    return str(base + 1), str(base + 2)


def nft_ruleset(table: str, tap: str, host_ip: str, proxy_port: int) -> str:
    return (
        f"table inet {table} {{\n"
        f"  chain input {{\n"
        f"    type filter hook input priority -10; policy accept;\n"
        f'    iifname "{tap}" ip daddr {host_ip} tcp dport {proxy_port} accept\n'
        f'    iifname "{tap}" drop\n'
        f"  }}\n"
        f"  chain forward {{\n"
        f"    type filter hook forward priority -10; policy accept;\n"
        f'    iifname "{tap}" drop\n'
        f'    oifname "{tap}" drop\n'
        f"  }}\n"
        f"}}\n"
    )


@dataclass
class HostNetwork:
    vm_id: str
    host_ip: str
    guest_ip: str
    proxy_port: int
    runner: Runner
    up: bool = False
    tap_user: int | None = None  # owner of the tap when Firecracker runs unprivileged under the jailer

    @property
    def tap(self) -> str:
        return f"sfc{self.vm_id[:8]}"  # interface names are max 15 chars

    @property
    def table(self) -> str:
        return f"skillab_fc_{self.vm_id[:8]}"

    def setup(self) -> None:
        self.up = True  # mark first so a partial setup is still torn down
        r = self.runner
        owner = ["user", str(self.tap_user)] if self.tap_user is not None else []
        r.run(["ip", "tuntap", "add", "dev", self.tap, "mode", "tap", *owner])
        r.run(["ip", "addr", "add", f"{self.host_ip}/30", "dev", self.tap])
        r.run(["ip", "link", "set", self.tap, "up"])
        r.run(["nft", "-f", "-"], stdin=nft_ruleset(self.table, self.tap, self.host_ip, self.proxy_port))

    def teardown(self) -> list[str]:
        errors: list[str] = []
        if not self.up:
            return errors
        for argv in (["nft", "delete", "table", "inet", self.table], ["ip", "link", "del", self.tap]):
            try:
                self.runner.run(argv, check=False)
            except Exception as exc:  # noqa: BLE001 - teardown must try every step
                errors.append(f"{' '.join(argv)}: {exc}")
        self.up = False
        return errors

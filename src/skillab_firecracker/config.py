"""Sandbox settings: resources, timeout, egress allowlist and host-side secrets."""

from __future__ import annotations

import fnmatch
import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Allow:
    """One allowlisted destination for guest egress (enforced by the host proxy).

    host      "api.openai.com", "*.example.com" or "localhost". Matching is case-insensitive.
    port      None matches any port.
    scheme    Scheme the proxy uses upstream. The guest always talks plain HTTP to the proxy, so the proxy can add
              credentials; "https" upgrades the hop to the real service.
    upstream  Optional "host:port" the proxy actually connects to (e.g. a guest "localhost:11434" -> the host's Ollama).
    """

    host: str
    port: int | None = None
    scheme: str = "https"
    upstream: str | None = None

    def matches(self, host: str, port: int | None) -> bool:
        if self.port is not None and port is not None and port != self.port:
            return False
        return fnmatch.fnmatchcase(host.lower().rstrip("."), self.host.lower())

    @classmethod
    def parse(cls, text: str) -> Allow:
        """"host", "host:port", "http://host:port" or "https://host"."""
        scheme = "https"
        if "://" in text:
            scheme, _, text = text.partition("://")
        host, _, port = text.partition(":")
        return cls(host=host, port=int(port) if port else None, scheme=scheme)


@dataclass(frozen=True)
class SecretRule:
    """A secret that only the host proxy ever sees.

    The guest gets the placeholder string (e.g. as its API key). When the guest sends a request to host, the proxy
    replaces the placeholder in the request headers with the real value, read from the host environment variable env
    (or value) at request time. The value is also scrubbed from responses before they reach the guest.
    """

    host: str
    placeholder: str
    env: str | None = None
    value: str | None = field(default=None, repr=False)

    def resolve(self) -> str:
        if self.value is not None:
            return self.value
        return os.environ.get(self.env or "", "")


def _env_path(name: str) -> Path | None:
    v = os.environ.get(name)
    return Path(v).expanduser() if v else None


@dataclass
class SandboxSpec:
    kernel: Path | None = None
    rootfs: Path | None = None
    firecracker_bin: str = "firecracker"
    jailer_bin: str | None = None  # set to run Firecracker under the jailer (chroot, uid/gid drop)
    jailer_uid: int = 65534
    jailer_gid: int = 65534
    vcpus: int = 1
    mem_mib: int = 512
    timeout_s: float = 120.0
    allow: list[Allow] = field(default_factory=list)
    secrets: list[SecretRule] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    net_rate_bytes_per_s: int | None = None  # optional tx/rx bandwidth cap on the guest NIC
    proxy_port: int = 3128
    workdir_base: Path | None = None
    boot_args_extra: str = ""
    vmm_cmd: list[str] | None = None  # test hook: run this instead of firecracker/jailer
    sudo: bool = False  # prefix host network commands with "sudo -n"

    @classmethod
    def from_env(cls, **kw) -> SandboxSpec:
        spec = cls(kernel=_env_path("SKILLAB_FC_KERNEL"), rootfs=_env_path("SKILLAB_FC_ROOTFS"),
                   firecracker_bin=os.environ.get("SKILLAB_FC_FIRECRACKER", "firecracker"),
                   jailer_bin=os.environ.get("SKILLAB_FC_JAILER") or None,
                   sudo=os.environ.get("SKILLAB_FC_SUDO", "").lower() in ("1", "true", "yes"))
        if os.environ.get("SKILLAB_FC_TIMEOUT"):
            spec.timeout_s = float(os.environ["SKILLAB_FC_TIMEOUT"])
        for k, v in kw.items():
            if v is not None:
                setattr(spec, k, v)
        return spec

    def validate(self) -> None:
        if self.vcpus < 1 or self.vcpus > 32:
            raise ValueError("vcpus must be 1-32")
        if self.mem_mib < 128:
            raise ValueError("mem_mib must be at least 128")
        if self.timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        if self.vmm_cmd is None:
            for name, p in (("kernel", self.kernel), ("rootfs", self.rootfs)):
                if not p or not Path(p).is_file():
                    raise ValueError(f"{name} image not found ({p or 'unset'}): set SKILLAB_FC_{name.upper()} or run 'skillab-firecracker doctor'")

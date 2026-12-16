"""Check whether this host can run SkilLab-Firecracker microVMs and say what to do next."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path


def _version(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip().splitlines()[0]
    except (OSError, IndexError, subprocess.SubprocessError):
        return ""


def checks() -> list[dict]:
    rows: list[dict] = []

    def add(name: str, ok: bool, detail: str, fix: str = "", required: bool = True) -> None:
        rows.append({"check": name, "ok": ok, "required": required, "detail": detail, "fix": "" if ok else fix})

    system = platform.system()
    if system != "Linux":
        add("linux", False, f"this is {system}", "Firecracker needs Linux with KVM. Use a Linux machine or VM with nested "
            "virtualization, or GitHub's ubuntu-latest runners. The unit tests, proxy and Router fake runtime still work here.")
        return rows
    add("linux", True, platform.release())
    kvm = Path("/dev/kvm")
    add("/dev/kvm", kvm.exists() and os.access(kvm, os.R_OK | os.W_OK),
        "present and writable" if kvm.exists() and os.access(kvm, os.R_OK | os.W_OK) else ("present, not writable" if kvm.exists() else "missing"),
        "enable hardware virtualization (bare metal or nested virt); then 'sudo setfacl -m u:$USER:rw /dev/kvm' or add yourself to the kvm group")
    fc = os.environ.get("SKILLAB_FC_FIRECRACKER", "firecracker")
    fcp = shutil.which(fc)
    add("firecracker", bool(fcp), _version([fc, "--version"]) if fcp else "not found",
        "use the Docker setup (docker compose run --rm host) or download a release from github.com/firecracker-microvm/firecracker")
    jl = os.environ.get("SKILLAB_FC_JAILER", "jailer")
    add("jailer", bool(shutil.which(jl)), "found" if shutil.which(jl) else "not found (optional)", "ships in the same release archive", required=False)
    for env, what in (("SKILLAB_FC_KERNEL", "guest kernel"), ("SKILLAB_FC_ROOTFS", "guest rootfs")):
        p = os.environ.get(env)
        add(what, bool(p and Path(p).is_file()), p or f"{env} unset",
            f"set {env}" + (" (scripts/fetch-firecracker.sh)" if env == "SKILLAB_FC_KERNEL" else " (skillab-firecracker build-rootfs)"))
    for tool, fix in (("ip", "install iproute2"), ("nft", "install nftables"), ("mkfs.ext4", "install e2fsprogs"),
                      ("docker", "install Docker (only needed to build a rootfs)")):
        add(tool, bool(shutil.which(tool)), "found" if shutil.which(tool) else "not found", fix, required=tool != "docker")
    root = hasattr(os, "geteuid") and os.geteuid() == 0
    sudo = os.environ.get("SKILLAB_FC_SUDO", "").lower() in ("1", "true", "yes")
    add("network privileges", root or sudo, "root" if root else ("sudo -n (SKILLAB_FC_SUDO=1)" if sudo else "not root"),
        "run as root, or set SKILLAB_FC_SUDO=1 with passwordless sudo for ip/nft")
    return rows


def ready(rows: list[dict]) -> bool:
    return all(r["ok"] for r in rows if r["required"])

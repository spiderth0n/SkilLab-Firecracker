"""Firecracker machine config and the command that starts it (directly or under the jailer).

Firecracker runs with --no-api --config-file, so the whole VM is described up front and there is no control socket.
"""

from __future__ import annotations

from pathlib import Path

from .config import SandboxSpec

GUEST_MAC = "06:00:AC:10:00:02"


def boot_args(host_ip: str, guest_ip: str, extra: str = "") -> str:
    ip = f"ip={guest_ip}::{host_ip}:255.255.255.252::eth0:off"
    return f"console=ttyS0 reboot=k panic=1 pci=off quiet init=/sbin/skillab-init {ip} {extra}".strip()


def machine_config(spec: SandboxSpec, kernel: str, rootfs: str, task: str, tap: str, host_ip: str, guest_ip: str) -> dict:
    nic: dict = {"iface_id": "eth0", "guest_mac": GUEST_MAC, "host_dev_name": tap}
    if spec.net_rate_bytes_per_s:
        bucket = {"bandwidth": {"size": spec.net_rate_bytes_per_s, "refill_time": 1000}}
        nic["rx_rate_limiter"] = nic["tx_rate_limiter"] = bucket
    return {
        "boot-source": {"kernel_image_path": kernel, "boot_args": boot_args(host_ip, guest_ip, spec.boot_args_extra)},
        "drives": [
            {"drive_id": "rootfs", "path_on_host": rootfs, "is_root_device": True, "is_read_only": False},
            {"drive_id": "task", "path_on_host": task, "is_root_device": False, "is_read_only": True},
        ],
        "machine-config": {"vcpu_count": spec.vcpus, "mem_size_mib": spec.mem_mib, "smt": False},
        "network-interfaces": [nic],
    }


def vmm_argv(spec: SandboxSpec, vm_id: str, config_path: Path, chroot_base: Path | None = None) -> list[str]:
    if spec.vmm_cmd is not None:
        return [*spec.vmm_cmd, "--no-api", "--config-file", str(config_path)]
    if spec.jailer_bin:
        # Inside the chroot the config file sits at the root; jailer chroots, drops to uid/gid, then execs firecracker.
        return [spec.jailer_bin, "--id", vm_id, "--exec-file", spec.firecracker_bin, "--uid", str(spec.jailer_uid),
                "--gid", str(spec.jailer_gid), "--chroot-base-dir", str(chroot_base), "--cgroup-version", "2", "--",
                "--no-api", "--config-file", config_path.name]
    return [spec.firecracker_bin, "--no-api", "--config-file", str(config_path)]

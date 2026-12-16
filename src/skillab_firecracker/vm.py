"""MicroVM lifecycle: create -> run -> destroy, with teardown guaranteed on success, failure and timeout."""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .config import SandboxSpec
from .network import HostNetwork, Runner, pick_subnet
from .proxy import EgressProxy
from .vmm import machine_config, vmm_argv

MARK_START, MARK_END = "<<<SKILLAB-RESULT ", ">>>"


class SandboxError(RuntimeError):
    pass


def _copy_sparse(src: Path, dst: Path) -> None:
    if shutil.which("cp") and os.name == "posix":
        if subprocess.run(["cp", "--reflink=auto", "--sparse=always", str(src), str(dst)], capture_output=True).returncode == 0:
            return
    shutil.copyfile(src, dst)


@dataclass
class RunResult:
    vm_id: str
    ok: bool = False
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    guest: dict[str, Any] = field(default_factory=dict)
    timed_out: bool = False
    error: str = ""
    elapsed_ms: int = 0
    egress: list[dict] = field(default_factory=list)
    console_tail: str = ""
    teardown_errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def parse_console(text: str) -> dict[str, Any] | None:
    i = text.rfind(MARK_START)
    if i < 0:
        return None
    j = text.find(MARK_END, i)
    if j < 0:
        return None
    try:
        return json.loads(base64.b64decode(text[i + len(MARK_START) : j]))
    except ValueError:
        return None


def encode_task(task: dict[str, Any]) -> bytes:
    data = json.dumps(task).encode()
    return data + b"\0" * ((-len(data)) % 4096)


class MicroVM:
    """One throwaway VM. Use as a context manager, or call create()/run()/destroy() (destroy is idempotent)."""

    def __init__(self, spec: SandboxSpec, runner: Runner | None = None, proxy_bind: str | None = None):
        spec.validate()
        self.spec = spec
        self.id = uuid.uuid4().hex[:12]
        self.runner = runner or Runner(sudo=spec.sudo)
        host_ip, guest_ip = pick_subnet()
        self.net = HostNetwork(self.id, host_ip, guest_ip, spec.proxy_port, self.runner)
        self.proxy_bind = proxy_bind
        self.workdir: Path | None = None
        self.proxy: EgressProxy | None = None
        self.proc: subprocess.Popen | None = None
        self.destroyed = False
        self.teardown_errors: list[str] = []

    # ---------------------------------------------------------------- lifecycle

    def create(self, task: dict[str, Any]) -> None:
        payload = encode_task({**task, "proxy": f"http://{self.net.host_ip}:{self.spec.proxy_port}"})
        for sv in (s.resolve() for s in self.spec.secrets):
            if sv and sv.encode() in payload:
                raise SandboxError("refusing to start: a host secret appears in the task sent to the guest")
        base = self.spec.workdir_base
        self.workdir = Path(tempfile.mkdtemp(prefix=f"skillab-fc-{self.id}-", dir=str(base) if base else None))
        root = self.workdir
        if self.spec.jailer_bin and self.spec.vmm_cmd is None:
            root = self.workdir / Path(self.spec.firecracker_bin).name / self.id / "root"
            root.mkdir(parents=True)
        (root / "task.img").write_bytes(payload)
        if self.spec.vmm_cmd is None:
            shutil.copyfile(self.spec.kernel, root / "vmlinux")  # type: ignore[arg-type]
            _copy_sparse(Path(self.spec.rootfs), root / "rootfs.ext4")  # fresh copy: nothing persists between runs  # type: ignore[arg-type]
        jailed = bool(self.spec.jailer_bin and self.spec.vmm_cmd is None)
        if jailed:
            for n in ("vmlinux", "rootfs.ext4", "task.img"):
                os.chown(root / n, self.spec.jailer_uid, self.spec.jailer_gid)
            self.net.tap_user = self.spec.jailer_uid
        names = ("/vmlinux", "/rootfs.ext4", "/task.img") if jailed else tuple(str(root / n) for n in ("vmlinux", "rootfs.ext4", "task.img"))
        self.net.setup()
        bind = self.proxy_bind or self.net.host_ip
        self.proxy = EgressProxy(bind, self.spec.proxy_port, self.spec.allow, self.spec.secrets, self.spec.timeout_s).start()
        cfg = machine_config(self.spec, *names, self.net.tap, self.net.host_ip, self.net.guest_ip)
        (root / "vm.json").write_text(json.dumps(cfg, indent=2))
        self._config_path = root / "vm.json"

    def run(self) -> RunResult:
        res = RunResult(self.id)
        argv = vmm_argv(self.spec, self.id, self._config_path, self.workdir)
        t0 = time.monotonic()
        out: list[str] = []
        self.proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     cwd=str(self.workdir))

        def pump() -> None:
            assert self.proc and self.proc.stdout
            for line in iter(self.proc.stdout.readline, b""):
                out.append(line.decode(errors="replace"))

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        try:
            self.proc.wait(timeout=self.spec.timeout_s)
        except subprocess.TimeoutExpired:
            res.timed_out = True
            res.error = f"timed out after {self.spec.timeout_s:g}s; VM killed"
            self._kill()
        reader.join(timeout=5)
        console = "".join(out)
        res.elapsed_ms = int((time.monotonic() - t0) * 1000)
        res.console_tail = console[-4000:]
        data = parse_console(console)
        if data:
            res.exit_code = data.get("exit_code")
            res.stdout, res.stderr = data.get("stdout", ""), data.get("stderr", "")
            res.guest = data.get("guest", {})
            if data.get("error"):
                res.error = res.error or str(data["error"])
            res.ok = res.exit_code == 0 and not res.timed_out
        elif not res.error:
            res.error = f"no result from the guest (vmm exit code {self.proc.returncode})"
        res.egress = list(self.proxy.log) if self.proxy else []
        return res

    def _kill(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.teardown_errors.append("vmm process did not exit after SIGKILL")

    def destroy(self) -> list[str]:
        if self.destroyed:
            return self.teardown_errors
        for step in (self._kill, self._stop_proxy, self._net_down, self._rm_workdir):
            try:
                step()
            except Exception as exc:  # noqa: BLE001 - every teardown step runs
                self.teardown_errors.append(f"{step.__name__}: {exc}")
        self.destroyed = True
        return self.teardown_errors

    def _stop_proxy(self) -> None:
        if self.proxy:
            self.proxy.stop()

    def _net_down(self) -> None:
        self.teardown_errors.extend(self.net.teardown())

    def _rm_workdir(self) -> None:
        if self.workdir and self.workdir.exists():
            shutil.rmtree(self.workdir, ignore_errors=False, onerror=self._rm_with_privilege)

    def _rm_with_privilege(self, func, path, exc_info) -> None:
        # the jailer creates root-owned device nodes in the chroot
        self.runner.run(["rm", "-rf", str(self.workdir)], check=False)

    def __enter__(self) -> MicroVM:
        return self

    def __exit__(self, *exc) -> None:
        self.destroy()

    def state(self) -> dict[str, Any]:
        """What is left of this VM on the host (all False/None after destroy)."""
        return {"vmm_running": bool(self.proc and self.proc.poll() is None),
                "workdir_exists": bool(self.workdir and self.workdir.exists()),
                "network_up": self.net.up, "proxy_running": bool(self.proxy and self.proxy._thread and self.proxy._thread.is_alive())}


def run_task(spec: SandboxSpec, task: dict[str, Any], runner: Runner | None = None, proxy_bind: str | None = None) -> RunResult:
    """Create a VM, run one task in it and destroy it, whatever happens.

    task: {"argv": [...], "stdin": "...", "env": {...}, "timeout": seconds}. Secrets must not be in it (checked).
    """
    vm = MicroVM(spec, runner, proxy_bind)
    try:
        vm.create({**task, "env": {**spec.env, **task.get("env", {})}})
        res = vm.run()
    except Exception as exc:  # noqa: BLE001
        res = RunResult(vm.id, error=f"{type(exc).__name__}: {exc}")
    finally:
        errors = vm.destroy()
    res.teardown_errors = errors
    return res

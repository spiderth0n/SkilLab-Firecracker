"""PID 1 inside the guest: mount the basics, read the task drive, run the task, print the result, power off.

Stdlib only. The rootfs builder installs this as /sbin/skillab-agent.py with a /sbin/skillab-init shell wrapper.
The task arrives on the read-only second drive (/dev/vdb) as NUL-padded JSON. The result goes to the serial console
between markers; the host reads it from Firecracker's stdout. Nothing secret is ever in the task.
"""

import base64
import ctypes
import json
import os
import platform
import subprocess
import sys

MARK_START, MARK_END = "<<<SKILLAB-RESULT ", ">>>"
libc = ctypes.CDLL(None, use_errno=True)


def mount(src, target, fstype, flags=0):
    os.makedirs(target, exist_ok=True)
    libc.mount(src.encode(), target.encode(), fstype.encode(), flags, None)


def emit(result):
    data = base64.b64encode(json.dumps(result).encode()).decode()
    sys.stdout.write("\n" + MARK_START + data + MARK_END + "\n")
    sys.stdout.flush()


def power_off():
    os.sync()
    libc.reboot(0x01234567)  # RB_AUTOBOOT; with reboot=k Firecracker exits on guest reboot


def main():
    mount("proc", "/proc", "proc")
    mount("sysfs", "/sys", "sysfs")
    if not os.path.exists("/dev/vdb"):
        mount("devtmpfs", "/dev", "devtmpfs")
    mount("tmpfs", "/tmp", "tmpfs")
    result = {"guest": {"kernel": platform.release(), "hostname": platform.node()}}
    try:
        with open("/dev/vdb", "rb") as fh:
            task = json.loads(fh.read().rstrip(b"\0"))
        env = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root", "LANG": "C.UTF-8"}
        if task.get("proxy"):
            for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
                env[k] = task["proxy"]
            env["NO_PROXY"] = env["no_proxy"] = ""
        env.update({str(k): str(v) for k, v in (task.get("env") or {}).items()})
        p = subprocess.run(task["argv"], input=task.get("stdin", ""), capture_output=True, text=True, env=env, cwd="/tmp",
                           timeout=task.get("timeout"))
        result.update(exit_code=p.returncode, stdout=p.stdout[-200000:], stderr=p.stderr[-50000:])
    except Exception as exc:  # report, never hang
        result.update(exit_code=None, error=f"{type(exc).__name__}: {exc}")
    emit(result)
    power_off()


if __name__ == "__main__":
    try:
        main()
    finally:
        power_off()

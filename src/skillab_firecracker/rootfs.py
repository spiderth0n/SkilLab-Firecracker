"""Build a guest rootfs (ext4) from any Dockerfile: docker build -> export -> add the SkilLab init -> mkfs.ext4 -d.

The image needs python3 (the guest agent is stdlib Python). guest/Dockerfile in this repo is the default image and also
installs skillab-router so sandboxed skill calls can run in the guest.
"""

from __future__ import annotations

import hashlib
import tempfile
from importlib import resources
from pathlib import Path

from .network import Runner

INIT_WRAPPER = "#!/bin/sh\nexport PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\nexec python3 /sbin/skillab-agent.py\n"


def build_rootfs(dockerfile: str | Path, context: str | Path, out: str | Path, size_mib: int = 1536,
                 runner: Runner | None = None) -> Path:
    runner = runner or Runner()
    dockerfile, context, out = Path(dockerfile), Path(context), Path(out)
    tag = "skillab-fc-guest:" + hashlib.sha256(str(dockerfile.resolve()).encode()).hexdigest()[:12]
    runner.run(["docker", "build", "-f", str(dockerfile), "-t", tag, str(context)])
    cid = runner.run(["docker", "create", tag]).stdout.strip()
    with tempfile.TemporaryDirectory(prefix="skillab-fc-rootfs-") as tmp:
        tar_path, staging = Path(tmp) / "fs.tar", Path(tmp) / "fs"
        try:
            runner.run(["docker", "export", cid, "-o", str(tar_path)])
        finally:
            runner.run(["docker", "rm", cid], check=False)
        staging.mkdir()
        runner.run(["tar", "-xf", str(tar_path), "-C", str(staging)])
        install_init(staging)
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "wb") as fh:
            fh.truncate(size_mib * 1024 * 1024)
        runner.run(["mkfs.ext4", "-F", "-q", "-L", "skillab-root", "-d", str(staging), str(out)])
    return out


def install_init(staging: Path) -> None:
    sbin = staging / "sbin"
    if sbin.is_symlink():  # merged-usr images: /sbin -> usr/sbin
        sbin = staging / str(sbin.readlink()).lstrip("/")
    sbin.mkdir(parents=True, exist_ok=True)
    agent = resources.files("skillab_firecracker.guest").joinpath("agent.py").read_text()
    (sbin / "skillab-agent.py").write_text(agent)
    (sbin / "skillab-init").write_text(INIT_WRAPPER)
    (sbin / "skillab-init").chmod(0o755)


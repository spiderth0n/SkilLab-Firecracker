import subprocess
import sys
from pathlib import Path

import pytest

from skillab_firecracker.config import SandboxSpec
from skillab_firecracker.network import Runner

FAKE_VMM = [sys.executable, str(Path(__file__).with_name("fake_vmm.py"))]


class RecordingRunner(Runner):
    def __init__(self, fail_on: str | None = None):
        super().__init__()
        self.calls: list[list[str]] = []
        self.fail_on = fail_on

    def run(self, argv, stdin=None, check=True):
        self.calls.append(list(argv))
        if self.fail_on and self.fail_on in " ".join(argv):
            raise subprocess.CalledProcessError(1, argv, "", "boom")
        return subprocess.CompletedProcess(argv, 0, "cid123\n", "")


@pytest.fixture
def runner():
    return RecordingRunner()


@pytest.fixture
def spec(tmp_path):
    return SandboxSpec(vmm_cmd=FAKE_VMM, proxy_port=0, timeout_s=30, workdir_base=tmp_path)

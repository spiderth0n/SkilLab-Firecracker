"""SkilLab-Firecracker: run a SkilLab skill or SkilLab-Router task inside a throwaway Firecracker microVM.

Each run gets its own guest kernel, a fresh copy of the rootfs, a tap device whose only reachable address is a
host-side egress proxy (allowlist + secret injection), CPU/memory limits and a wall-clock timeout. The VM, tap,
firewall table and work directory are destroyed when the run ends, also on errors and timeouts.
"""

from .config import Allow, SandboxSpec, SecretRule
from .vm import MicroVM, RunResult, run_task

__version__ = "0.1.0"
__all__ = ["Allow", "MicroVM", "RunResult", "SandboxSpec", "SecretRule", "__version__", "run_task"]

"""The operations shared by the CLI, the HTTP API and the MCP server. Every result carries next_options."""

from __future__ import annotations

from typing import Any

from . import doctor
from .config import Allow, SandboxSpec
from .vm import run_task


def do_doctor() -> dict[str, Any]:
    rows = doctor.checks()
    ok = doctor.ready(rows)
    nxt = (["skillab-firecracker run <skill> \"<request>\"", "skillab-firecracker exec -- uname -a"] if ok else
           [r["fix"] for r in rows if not r["ok"] and r["required"]][:3] + ["docker compose run --rm host doctor"])
    return {"ready": ok, "checks": rows, "next_options": nxt}


def do_exec(argv: list[str], allow: list[str] | None = None, timeout: float | None = None, vcpus: int | None = None,
            mem_mib: int | None = None, stdin: str = "") -> dict[str, Any]:
    spec = SandboxSpec.from_env(timeout_s=timeout, vcpus=vcpus, mem_mib=mem_mib)
    spec.allow = [Allow.parse(a) for a in allow or []]
    res = run_task(spec, {"argv": argv, "stdin": stdin}).to_dict()
    res["next_options"] = ["Allow another host with --allow <host>", "Raise --timeout or --mem for heavier work",
                           "Run a skill: skillab-firecracker run <skill> \"<request>\""]
    return res


def do_run(skill: str, request: str, provider: str | None = None, timeout: float | None = None) -> dict[str, Any]:
    try:
        from skillab_router.config import RouterConfig
        from skillab_router.router import Router
    except ImportError:
        return {"status": "error", "error": "skillab-router is not installed on the host",
                "next_options": ["pip install 'skillab-firecracker[router]'", "skillab-firecracker exec -- <command>"]}
    from skillab_router import runtimes

    from .router_backend import FirecrackerRuntime

    runtimes.register_runtime("firecracker", lambda: FirecrackerRuntime(SandboxSpec.from_env(timeout_s=timeout)))
    router = Router(RouterConfig.from_env(provider=provider))
    res = router.route(request, skill=skill, clarify=False, runtime="firecracker").to_dict()
    return res

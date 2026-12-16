"""skillab-firecracker: doctor, run (a SkilLab skill in a microVM), exec (any command), build-rootfs, serve, mcp."""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__, actions


def _next(opts: list[str]) -> None:
    if opts:
        print("\nNext options:")
        for i, o in enumerate(opts, 1):
            print(f"  {i}. {o}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="skillab-firecracker", description="Run SkilLab skills inside throwaway Firecracker microVMs.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("doctor", help="check /dev/kvm, firecracker, kernel, rootfs and network tools")
    d.add_argument("--json", action="store_true")
    r = sub.add_parser("run", help="run a SkilLab skill in a microVM via SkilLab-Router")
    r.add_argument("skill")
    r.add_argument("request")
    r.add_argument("--provider", "-p", help="fake (default), openai:<model>, ollama:<model>, ...")
    r.add_argument("--timeout", type=float)
    r.add_argument("--json", action="store_true")
    e = sub.add_parser("exec", help="run any command in a microVM: exec [--allow host] -- cmd args")
    e.add_argument("--allow", action="append", default=[], help="allowlisted host (repeatable): api.example.com, *.example.com, http://host:port")
    e.add_argument("--timeout", type=float)
    e.add_argument("--vcpus", type=int)
    e.add_argument("--mem", type=int, dest="mem_mib")
    e.add_argument("--json", action="store_true")
    e.add_argument("argv", nargs=argparse.REMAINDER)
    b = sub.add_parser("build-rootfs", help="build a guest ext4 rootfs from a Dockerfile")
    b.add_argument("--dockerfile", default="guest/Dockerfile")
    b.add_argument("--context", default=".")
    b.add_argument("--out", default="rootfs.ext4")
    b.add_argument("--size-mib", type=int, default=1536)
    s = sub.add_parser("serve", help="HTTP API on 127.0.0.1")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8791)
    sub.add_parser("mcp", help="MCP server on stdio")
    a = ap.parse_args(argv)

    if a.cmd == "doctor":
        res = actions.do_doctor()
        if a.json:
            print(json.dumps(res, indent=2))
        else:
            for row in res["checks"]:
                mark = "ok " if row["ok"] else ("-- " if not row["required"] else "!! ")
                print(f"{mark}{row['check']}: {row['detail']}" + (f"\n    fix: {row['fix']}" if row["fix"] else ""))
            print("\nReady to run microVMs." if res["ready"] else "\nNot ready: Linux with KVM (/dev/kvm), firecracker, a kernel and a rootfs are required.")
            _next(res["next_options"])
        return 0 if res["ready"] else 1
    if a.cmd == "run":
        res = actions.do_run(a.skill, a.request, a.provider, a.timeout)
        if a.json:
            print(json.dumps(res, indent=2))
        else:
            print(res.get("display") or res.get("error") or res.get("speech", ""))
            _next(res.get("next_options", []))
        return 0 if res.get("status") in ("ok", "healed") else 1
    if a.cmd == "exec":
        cmd = a.argv[1:] if a.argv[:1] == ["--"] else a.argv
        if not cmd:
            ap.error("exec needs a command after --")
        res = actions.do_exec(cmd, a.allow, a.timeout, a.vcpus, a.mem_mib)
        if a.json:
            print(json.dumps(res, indent=2))
        else:
            sys.stdout.write(res["stdout"])
            sys.stderr.write(res["stderr"])
            print(f"\n[vm {res['vm_id']}] exit={res['exit_code']} kernel={res['guest'].get('kernel')} {res['elapsed_ms']}ms"
                  + (f" error: {res['error']}" if res["error"] else ""))
            _next(res["next_options"])
        return 0 if res["ok"] else 1
    if a.cmd == "build-rootfs":
        from .rootfs import build_rootfs

        out = build_rootfs(a.dockerfile, a.context, a.out, a.size_mib)
        print(f"Built {out}")
        _next([f"export SKILLAB_FC_ROOTFS={out}", "skillab-firecracker doctor"])
        return 0
    if a.cmd == "serve":
        from .api import serve

        serve(a.host, a.port)
        return 0
    if a.cmd == "mcp":
        from .mcp_server import serve as mcp_serve

        mcp_serve()
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

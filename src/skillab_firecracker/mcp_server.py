"""MCP server on stdio (JSON-RPC 2.0, newline-delimited): tools doctor, run_skill, exec_sandboxed."""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from . import __version__, actions

S = {"type": "string"}
TOOLS = [
    {"name": "doctor", "description": "Check whether this host can run Firecracker microVMs (Linux + /dev/kvm) and what to fix.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "run_skill", "description": "Run a SkilLab skill inside a throwaway Firecracker microVM via SkilLab-Router.",
     "inputSchema": {"type": "object", "properties": {"skill": S, "request": S, "provider": S}, "required": ["skill", "request"]}},
    {"name": "exec_sandboxed", "description": "Run a command in a throwaway microVM with deny-by-default egress.",
     "inputSchema": {"type": "object", "properties": {"argv": {"type": "array", "items": S}, "allow": {"type": "array", "items": S},
                                                      "timeout": {"type": "number"}}, "required": ["argv"]}},
]


def call(name: str, a: dict[str, Any]) -> dict[str, Any]:
    if name == "doctor":
        return actions.do_doctor()
    if name == "run_skill":
        return actions.do_run(a["skill"], a["request"], a.get("provider"))
    if name == "exec_sandboxed":
        return actions.do_exec(a["argv"], a.get("allow"), a.get("timeout"))
    raise KeyError(name)


def handle(msg: dict[str, Any]) -> dict[str, Any] | None:
    mid, method = msg.get("id"), msg.get("method")
    if mid is None:
        return None
    if method == "initialize":
        result: Any = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                       "serverInfo": {"name": "skillab-firecracker", "version": __version__},
                       "instructions": "Call doctor first. Every result has next_options."}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        p = msg.get("params") or {}
        try:
            out = call(p.get("name", ""), p.get("arguments") or {})
            result = {"content": [{"type": "text", "text": json.dumps(out)}], "isError": False}
        except Exception as exc:  # noqa: BLE001
            result = {"content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}], "isError": True}
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def serve(stdin: TextIO | None = None, stdout: TextIO | None = None) -> None:
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    for line in stdin:
        if not line.strip():
            continue
        reply = handle(json.loads(line))
        if reply is not None:
            stdout.write(json.dumps(reply) + "\n")
            stdout.flush()

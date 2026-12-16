"""SkilLab-Router runtime backend: run a provider call for a skill inside a Firecracker microVM.

SkilLab-Router loads this as runtime "firecracker" (skill.yaml "runtime: firecracker" / "sandbox: true", or a request
flag). The host keeps the real provider settings; the guest gets placeholders, http:// service URLs and an allowlist
that contains only the provider's own host.
"""

from __future__ import annotations

import json
import secrets
from dataclasses import replace
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from .config import Allow, SandboxSpec, SecretRule
from .vm import RunResult, run_task


def guest_payload(provider: Any) -> tuple[dict[str, Any], list[Allow], list[SecretRule]]:
    """Split a host provider into (guest payload, allowlist, secret rules). Real secret values stay on the host."""
    settings: dict[str, Any] = {}
    allow: list[Allow] = []
    hosts: list[str] = []
    secret_settings = {s.name for s in getattr(provider, "settings", ()) if getattr(s, "secret", False)}
    for name, value in (getattr(provider, "config", None) or {}).items():
        if value is None or name in secret_settings:
            continue
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            u = urlsplit(value)
            port = u.port
            upstream = None
            if u.hostname in ("localhost", "127.0.0.1", "::1"):
                upstream = f"127.0.0.1:{port or 80}"
            allow.append(Allow(u.hostname or "", port, u.scheme, upstream))
            hosts.append(u.hostname or "")
            value = urlunsplit(("http", u.netloc, u.path, u.query, u.fragment))
        settings[name] = value
    rules: list[SecretRule] = []
    for name in sorted(secret_settings):
        real = (provider.config or {}).get(name)
        if not real:
            continue
        ph = f"skillab-sandbox-{name}-{secrets.token_hex(8)}"
        settings[name] = ph
        for h in hosts:
            rules.append(SecretRule(h, ph, value=str(real)))
    payload = {"provider": getattr(provider, "name", "fake"), "model": getattr(provider, "model", ""), "settings": settings}
    return payload, allow, rules


class FirecrackerRuntime:
    name = "firecracker"

    def __init__(self, spec: SandboxSpec | None = None, runner: Any = None, proxy_bind: str | None = None):
        self.spec = spec
        self.runner, self.proxy_bind = runner, proxy_bind
        self.last: RunResult | None = None

    def complete(self, provider: Any, messages: list[dict], max_tokens: int = 1200, json_mode: bool = False):
        from skillab_router.providers import Completion, ProviderError

        payload, allow, rules = guest_payload(provider)
        payload.update(messages=messages, max_tokens=max_tokens, json_mode=json_mode)
        base = self.spec or SandboxSpec.from_env()
        spec = replace(base, allow=[*base.allow, *allow], secrets=[*base.secrets, *rules])
        task = {"argv": ["python3", "-m", "skillab_firecracker.guest.call"], "stdin": json.dumps(payload)}
        res = run_task(spec, task, self.runner, self.proxy_bind)
        self.last = res
        if not res.ok:
            detail = res.error or (res.stderr.strip().splitlines() or ["guest call failed"])[-1]
            raise ProviderError(f"firecracker sandbox run {res.vm_id} failed: {detail[:300]}")
        try:
            d = json.loads(res.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError) as exc:
            raise ProviderError(f"firecracker sandbox run {res.vm_id} returned no completion") from exc
        return Completion(d.get("text", ""), d.get("finish_reason", "stop"), d.get("model", ""),
                          {**(d.get("usage") or {}), "sandbox": {"runtime": "firecracker", "vm_id": res.vm_id,
                                                                 "guest_kernel": res.guest.get("kernel"), "elapsed_ms": res.elapsed_ms,
                                                                 "egress": res.egress}})

"""Run one SkilLab-Router provider call inside the guest (python -m skillab_firecracker.guest.call < payload.json).

The payload holds the provider name, model, non-secret settings (service URLs rewritten to http:// so the host proxy can
add credentials) and placeholder strings in place of every secret setting. Prints the completion as JSON.
"""

from __future__ import annotations

import json
import sys


def main() -> None:
    p = json.loads(sys.stdin.read())
    from skillab_router.providers import get_provider_class, make_provider

    if p["provider"] == "fake":
        prov = make_provider("fake")
    else:
        cls = get_provider_class(p["provider"])
        prov = cls(model=p.get("model") or None, **p.get("settings", {}))
    comp = prov.complete(p["messages"], max_tokens=p.get("max_tokens", 1200), json_mode=p.get("json_mode", False))
    print(json.dumps({"text": comp.text, "finish_reason": comp.finish_reason, "model": comp.model, "usage": comp.usage}))


if __name__ == "__main__":
    main()

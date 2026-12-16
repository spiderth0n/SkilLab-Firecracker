import pytest

from skillab_firecracker.router_backend import FirecrackerRuntime, guest_payload


class Setting:
    def __init__(self, name, secret=False):
        self.name, self.secret = name, secret


class OpenAIish:
    name, model = "openai", "gpt-x"
    settings = (Setting("api_key", True), Setting("base_url"))
    config = {"api_key": "sk-host-only", "base_url": "https://api.openai.com/v1"}


class Ollamaish:
    name, model = "ollama", "qwen"
    settings = (Setting("host"),)
    config = {"host": "http://localhost:11434"}


def test_guest_payload_keeps_secrets_on_host():
    payload, allow, rules = guest_payload(OpenAIish())
    assert "sk-host-only" not in str(payload)
    assert payload["settings"]["base_url"] == "http://api.openai.com/v1"
    assert payload["settings"]["api_key"].startswith("skillab-sandbox-api_key-")
    assert [(a.host, a.scheme) for a in allow] == [("api.openai.com", "https")]
    assert rules[0].resolve() == "sk-host-only" and rules[0].placeholder == payload["settings"]["api_key"]


def test_local_ollama_is_mapped_to_the_host():
    _, allow, rules = guest_payload(Ollamaish())
    assert allow[0].upstream == "127.0.0.1:11434" and allow[0].scheme == "http" and rules == []


def test_router_skill_call_through_mocked_vm(spec, runner):
    pytest.importorskip("skillab_router")
    from skillab_router import runtimes
    from skillab_router.config import RouterConfig
    from skillab_router.router import Router

    rt = FirecrackerRuntime(spec, runner, proxy_bind="127.0.0.1")
    runtimes.register_runtime("firecracker", lambda: rt)
    try:
        res = Router(RouterConfig(provider="fake")).route("Create an incident postmortem", clarify=False, runtime="firecracker")
    finally:
        runtimes.register_runtime("firecracker", runtimes._firecracker)
    assert res.status in ("ok", "healed"), res.notes
    assert res.sandbox["runtime"] == "firecracker" and res.sandbox["guest_kernel"] == "6.1.0-fake-guest"

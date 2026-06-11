from types import SimpleNamespace

import pytest

from swarm.functions.schemas import ObservationDraft
from swarm.providers.anthropic_provider import AnthropicProvider
from swarm.providers.base import ProviderRefusal
from swarm.providers.scripted import ScriptedProvider, ScriptExhausted


def test_scripted_provider_is_deterministic():
    provider = ScriptedProvider(
        {ObservationDraft: [ObservationDraft(statements=["a"]), ObservationDraft(statements=["b"])]}
    )
    first = provider.parse(system="s", prompt="p1", schema=ObservationDraft)
    second = provider.parse(system="s", prompt="p2", schema=ObservationDraft)
    assert (first.statements, second.statements) == (["a"], ["b"])
    assert [p for _, p in provider.calls] == ["p1", "p2"]


def test_scripted_provider_exhaustion_names_schema_and_prompt():
    provider = ScriptedProvider({})
    with pytest.raises(ScriptExhausted, match="ObservationDraft"):
        provider.parse(system="s", prompt="the prompt", schema=ObservationDraft)


class _StubMessages:
    def __init__(self):
        self.kwargs = None

    def parse(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(parsed_output=ObservationDraft(statements=["stubbed"]))


def test_anthropic_provider_request_shape():
    stub = SimpleNamespace(messages=_StubMessages())
    provider = AnthropicProvider(client=stub)
    out = provider.parse(
        system="sys", prompt="hello", schema=ObservationDraft
    )
    assert out.statements == ["stubbed"]
    kwargs = stub.messages.kwargs
    assert kwargs["model"] == "claude-opus-4-8"
    assert kwargs["thinking"] == {"type": "adaptive"}
    assert kwargs["output_format"] is ObservationDraft
    assert kwargs["system"] == "sys"
    assert kwargs["messages"][0]["role"] == "user"


def test_anthropic_provider_serializes_context():
    stub = SimpleNamespace(messages=_StubMessages())
    provider = AnthropicProvider(client=stub)
    ctx = ObservationDraft(statements=["ctx-statement"])
    provider.parse(system="s", prompt="p", schema=ObservationDraft, context=[ctx])
    assert "ctx-statement" in stub.messages.kwargs["messages"][0]["content"]


def test_anthropic_provider_requires_key_offline(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    with pytest.raises(ProviderRefusal, match="ANTHROPIC_API_KEY"):
        AnthropicProvider()

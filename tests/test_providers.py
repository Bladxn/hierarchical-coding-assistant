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
    def __init__(self, fail_first: list[Exception] | None = None):
        self.kwargs = None
        self.calls = 0
        self._failures = list(fail_first or [])

    def parse(self, **kwargs):
        self.calls += 1
        if self._failures:
            raise self._failures.pop(0)
        self.kwargs = kwargs
        return SimpleNamespace(
            parsed_output=ObservationDraft(statements=["stubbed"]),
            usage=SimpleNamespace(
                input_tokens=120,
                output_tokens=30,
                cache_read_input_tokens=100,
                cache_creation_input_tokens=20,
            ),
        )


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
    # caching on by default: system is a cache-marked block
    assert kwargs["system"] == [
        {"type": "text", "text": "sys", "cache_control": {"type": "ephemeral"}}
    ]
    assert kwargs["messages"][0]["role"] == "user"


def test_anthropic_provider_caching_can_be_disabled():
    stub = SimpleNamespace(messages=_StubMessages())
    provider = AnthropicProvider(client=stub, enable_caching=False)
    provider.parse(system="sys", prompt="hello", schema=ObservationDraft)
    assert stub.messages.kwargs["system"] == "sys"


def test_anthropic_provider_serializes_context():
    stub = SimpleNamespace(messages=_StubMessages())
    provider = AnthropicProvider(client=stub)
    ctx = ObservationDraft(statements=["ctx-statement"])
    provider.parse(system="s", prompt="p", schema=ObservationDraft, context=[ctx])
    content = stub.messages.kwargs["messages"][0]["content"]
    assert "ctx-statement" in content and "p" in content


def test_anthropic_provider_cache_marks_large_context():
    stub = SimpleNamespace(messages=_StubMessages())
    provider = AnthropicProvider(client=stub)
    ctx = ObservationDraft(statements=["x" * 9000])
    provider.parse(system="s", prompt="the-prompt", schema=ObservationDraft, context=[ctx])
    content = stub.messages.kwargs["messages"][0]["content"]
    assert isinstance(content, list)
    assert content[0]["cache_control"] == {"type": "ephemeral"}  # stable context first
    assert content[1]["text"] == "the-prompt"  # variable prompt after the cache point


def test_anthropic_provider_captures_usage():
    stub = SimpleNamespace(messages=_StubMessages())
    provider = AnthropicProvider(client=stub)
    provider.parse(system="s", prompt="p", schema=ObservationDraft)
    assert provider.last_usage is not None
    assert provider.last_usage.input_tokens == 120
    assert provider.last_usage.cache_read_tokens == 100
    assert provider.last_usage.cache_write_tokens == 20


def test_anthropic_provider_retries_transient_errors():
    class Overloaded(Exception):
        status_code = 529

    stub = SimpleNamespace(messages=_StubMessages(fail_first=[Overloaded(), Overloaded()]))
    provider = AnthropicProvider(client=stub, sleep=lambda _: None)
    out = provider.parse(system="s", prompt="p", schema=ObservationDraft)
    assert out.statements == ["stubbed"]
    assert stub.messages.calls == 3


def test_anthropic_provider_does_not_retry_client_errors():
    class BadRequest(Exception):
        status_code = 400

    stub = SimpleNamespace(messages=_StubMessages(fail_first=[BadRequest()]))
    provider = AnthropicProvider(client=stub, sleep=lambda _: None)
    with pytest.raises(BadRequest):
        provider.parse(system="s", prompt="p", schema=ObservationDraft)
    assert stub.messages.calls == 1


def test_anthropic_provider_requires_key_offline(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    with pytest.raises(ProviderRefusal, match="ANTHROPIC_API_KEY"):
        AnthropicProvider()

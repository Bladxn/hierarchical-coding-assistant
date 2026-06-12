import json
from types import SimpleNamespace

import pytest

from swarm.functions.schemas import ObservationDraft
from swarm.providers.base import ProviderRefusal
from swarm.providers.openai_compat import OpenAICompatProvider


def _completion(*, parsed=None, content=None, refusal=None, cached=0):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(parsed=parsed, content=content, refusal=refusal)
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=100,
            completion_tokens=40,
            prompt_tokens_details=SimpleNamespace(cached_tokens=cached),
        ),
    )


class _StubCompletions:
    """Stub for client.chat.completions: scripted responses, recorded calls."""

    def __init__(self, parse_results=(), create_results=()):
        self._parse_results = list(parse_results)
        self._create_results = list(create_results)
        self.parse_calls: list[dict] = []
        self.create_calls: list[dict] = []

    def parse(self, **kwargs):
        self.parse_calls.append(kwargs)
        result = self._parse_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def create(self, **kwargs):
        self.create_calls.append(kwargs)
        result = self._create_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def make_provider(stub, mode="parse", **kwargs):
    client = SimpleNamespace(chat=SimpleNamespace(completions=stub))
    return OpenAICompatProvider(
        provider_name="testprov",
        model="test-model",
        api_key="k",
        structured_mode=mode,
        client=client,
        sleep=lambda _: None,
        **kwargs,
    )


def test_parse_mode_request_shape_and_result():
    stub = _StubCompletions(
        parse_results=[_completion(parsed=ObservationDraft(statements=["ok"]), cached=25)]
    )
    provider = make_provider(stub)
    out = provider.parse(system="sys", prompt="hello", schema=ObservationDraft)
    assert out.statements == ["ok"]
    call = stub.parse_calls[0]
    assert call["model"] == "test-model"
    assert call["response_format"] is ObservationDraft
    assert call["messages"][0] == {"role": "system", "content": "sys"}
    assert call["messages"][1]["content"] == "hello"
    # usage mapping incl. cached tokens split out of prompt tokens
    assert provider.last_usage.input_tokens == 75
    assert provider.last_usage.cache_read_tokens == 25
    assert provider.last_usage.output_tokens == 40


def test_parse_mode_context_is_serialized():
    stub = _StubCompletions(
        parse_results=[_completion(parsed=ObservationDraft(statements=["ok"]))]
    )
    provider = make_provider(stub)
    ctx = ObservationDraft(statements=["ctx-fact"])
    provider.parse(system="s", prompt="p", schema=ObservationDraft, context=[ctx])
    assert "ctx-fact" in stub.parse_calls[0]["messages"][1]["content"]


def test_parse_mode_refusal_raises():
    stub = _StubCompletions(parse_results=[_completion(parsed=None, refusal="nope")])
    provider = make_provider(stub)
    with pytest.raises(ProviderRefusal, match="nope"):
        provider.parse(system="s", prompt="p", schema=ObservationDraft)


def test_json_object_mode_validates_and_embeds_schema():
    raw = json.dumps({"statements": ["fact one"]})
    stub = _StubCompletions(create_results=[_completion(content=raw)])
    provider = make_provider(stub, mode="json_object")
    out = provider.parse(system="sys", prompt="p", schema=ObservationDraft)
    assert out.statements == ["fact one"]
    call = stub.create_calls[0]
    assert call["response_format"] == {"type": "json_object"}
    assert "JSON schema" in call["messages"][0]["content"]
    assert "statements" in call["messages"][0]["content"]


def test_json_object_mode_repairs_invalid_json():
    bad = json.dumps({"wrong_field": []})
    good = json.dumps({"statements": ["repaired"]})
    stub = _StubCompletions(
        create_results=[_completion(content=bad), _completion(content=good)]
    )
    provider = make_provider(stub, mode="json_object")
    out = provider.parse(system="s", prompt="p", schema=ObservationDraft)
    assert out.statements == ["repaired"]
    assert len(stub.create_calls) == 2
    # the repair turn feeds the validation error back
    repair_messages = stub.create_calls[1]["messages"]
    assert repair_messages[-2]["role"] == "assistant"
    assert "failed validation" in repair_messages[-1]["content"]


def test_json_object_mode_refuses_after_repair_exhaustion():
    bad = json.dumps({"wrong_field": []})
    stub = _StubCompletions(create_results=[_completion(content=bad)] * 3)
    provider = make_provider(stub, mode="json_object", max_repair_attempts=2)
    with pytest.raises(ProviderRefusal, match="ObservationDraft"):
        provider.parse(system="s", prompt="p", schema=ObservationDraft)
    assert len(stub.create_calls) == 3  # initial + 2 repairs


def test_retries_transient_errors():
    class Overloaded(Exception):
        status_code = 503

    stub = _StubCompletions(
        parse_results=[
            Overloaded(),
            _completion(parsed=ObservationDraft(statements=["ok"])),
        ]
    )
    provider = make_provider(stub)
    out = provider.parse(system="s", prompt="p", schema=ObservationDraft)
    assert out.statements == ["ok"]
    assert len(stub.parse_calls) == 2


def test_refuses_experiment_result_schema():
    from swarm.artifacts import ExperimentResult

    provider = make_provider(_StubCompletions())
    with pytest.raises(ProviderRefusal, match="never produce ExperimentResult"):
        provider.parse(system="s", prompt="p", schema=ExperimentResult)


def test_missing_key_refuses_at_construction():
    with pytest.raises(ProviderRefusal, match="no API key"):
        OpenAICompatProvider(provider_name="openai", model="m", api_key="")

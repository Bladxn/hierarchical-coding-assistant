from datetime import datetime, timezone

import pytest
from pydantic import BaseModel

from swarm.metrics import (
    BudgetExceeded,
    MeteredProvider,
    RunMeter,
    UsageRecord,
    estimate_cost,
)
from swarm.providers.base import Usage


class Draft(BaseModel):
    text: str = "ok"


class StubProvider:
    """Minimal LLMProvider that reports a fixed usage per call."""

    def __init__(self, usage: Usage | None):
        self._usage = usage
        self.last_usage: Usage | None = None
        self.calls = 0

    def parse(self, *, system, prompt, schema, context=()):
        self.calls += 1
        self.last_usage = self._usage
        return schema()


def make_record(usage: Usage, provider="anthropic", model="claude-opus-4-8") -> UsageRecord:
    return UsageRecord(
        ts=datetime.now(timezone.utc),
        provider=provider,
        model=model,
        schema_name="Draft",
        usage=usage,
        cost_usd=estimate_cost(provider, model, usage),
    )


def test_estimate_cost_known_model():
    usage = Usage(input_tokens=1_000_000, output_tokens=1_000_000)
    assert estimate_cost("anthropic", "claude-opus-4-8", usage) == pytest.approx(30.0)


def test_estimate_cost_cache_tokens():
    usage = Usage(cache_read_tokens=1_000_000, cache_write_tokens=1_000_000)
    assert estimate_cost("anthropic", "claude-opus-4-8", usage) == pytest.approx(6.75)


def test_estimate_cost_unknown_model_is_none():
    assert estimate_cost("deepseek", "deepseek-chat", Usage(input_tokens=100)) is None


def test_estimate_cost_local_provider_is_free():
    assert estimate_cost("ollama", "llama3.3", Usage(input_tokens=100)) == 0.0


def test_meter_round_trip_and_totals(tmp_path):
    path = tmp_path / "metrics.jsonl"
    meter = RunMeter(path)
    meter.record(make_record(Usage(input_tokens=100, output_tokens=50)))
    meter.record(make_record(Usage(input_tokens=200, cache_read_tokens=30)))

    reloaded = RunMeter(path)
    totals = reloaded.totals()
    assert totals["calls"] == 2
    assert totals["input_tokens"] == 300
    assert totals["output_tokens"] == 50
    assert totals["cache_read_tokens"] == 30
    assert totals["total_tokens"] == 380
    assert totals["cost_complete"] is True
    assert totals["cost_usd"] > 0


def test_totals_flag_incomplete_cost(tmp_path):
    meter = RunMeter(tmp_path / "metrics.jsonl")
    meter.record(make_record(Usage(input_tokens=10), provider="deepseek", model="deepseek-chat"))
    assert meter.totals()["cost_complete"] is False


def test_token_budget_enforced(tmp_path):
    meter = RunMeter(tmp_path / "metrics.jsonl", max_tokens=100)
    meter.check()  # under budget: fine
    meter.record(make_record(Usage(input_tokens=80, output_tokens=40)))
    with pytest.raises(BudgetExceeded, match="max_tokens"):
        meter.check()


def test_usd_budget_enforced(tmp_path):
    meter = RunMeter(tmp_path / "metrics.jsonl", max_usd=0.001)
    meter.record(make_record(Usage(input_tokens=1000, output_tokens=1000)))
    with pytest.raises(BudgetExceeded, match="max_usd"):
        meter.check()


def test_metered_provider_records_usage(tmp_path):
    meter = RunMeter(tmp_path / "metrics.jsonl")
    inner = StubProvider(Usage(input_tokens=10, output_tokens=5))
    metered = MeteredProvider(inner, meter, provider_name="anthropic", model="claude-opus-4-8")
    metered.parse(system="s", prompt="p", schema=Draft)
    metered.parse(system="s", prompt="p", schema=Draft)
    totals = meter.totals()
    assert totals["calls"] == 2
    assert totals["total_tokens"] == 30


def test_metered_provider_halts_before_spending(tmp_path):
    meter = RunMeter(tmp_path / "metrics.jsonl", max_tokens=10)
    inner = StubProvider(Usage(input_tokens=8, output_tokens=8))
    metered = MeteredProvider(inner, meter, provider_name="anthropic", model="claude-opus-4-8")
    with pytest.raises(BudgetExceeded):
        metered.parse(system="s", prompt="p", schema=Draft)  # crosses, flagged post-call
    assert inner.calls == 1
    with pytest.raises(BudgetExceeded):
        metered.parse(system="s", prompt="p", schema=Draft)  # pre-call check blocks
    assert inner.calls == 1  # second call never reached the provider


def test_metered_provider_tolerates_no_usage(tmp_path):
    meter = RunMeter(tmp_path / "metrics.jsonl")
    inner = StubProvider(None)
    metered = MeteredProvider(inner, meter, provider_name="scripted", model="scripted")
    metered.parse(system="s", prompt="p", schema=Draft)
    assert meter.totals()["calls"] == 0  # nothing reported, nothing recorded

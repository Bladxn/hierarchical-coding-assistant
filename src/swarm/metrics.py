"""Run metrics: per-call token usage, cost estimation, and hard budgets.

Usage records live in a sidecar ``metrics.jsonl`` next to the ledger, not
in the ledger itself: the ledger is content-addressed and idempotent, so
two identical usage records would silently dedupe — and telemetry is not
epistemic knowledge.

The RunMeter enforces VISION §8 Phase D's anchor: hard external
token/dollar budgets the economy cannot inflate away. MeteredProvider
checks the budget *before* every call, so an exhausted budget stops
spending rather than reporting overspend after the fact.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from pydantic import BaseModel

from swarm.providers.base import LLMProvider, TModel, Usage


class ModelPrice(BaseModel):
    """USD per million tokens."""

    input: float
    output: float
    cache_read: float
    cache_write: float


# $/Mtok. Cache reads bill at ~0.1x input, cache writes at ~1.25x input.
# Unknown models record usage with cost_usd=None rather than guessing.
PRICES: dict[str, ModelPrice] = {
    "claude-opus-4-8": ModelPrice(input=5.0, output=25.0, cache_read=0.5, cache_write=6.25),
    "claude-sonnet-4-6": ModelPrice(input=3.0, output=15.0, cache_read=0.3, cache_write=3.75),
    "claude-haiku-4-5": ModelPrice(input=1.0, output=5.0, cache_read=0.1, cache_write=1.25),
}

# Local inference servers cost nothing regardless of model name.
FREE_PROVIDERS = frozenset({"ollama", "vllm", "lmstudio", "scripted"})


def estimate_cost(provider: str, model: str, usage: Usage) -> float | None:
    if provider in FREE_PROVIDERS:
        return 0.0
    price = PRICES.get(model)
    if price is None:
        return None
    return (
        usage.input_tokens * price.input
        + usage.output_tokens * price.output
        + usage.cache_read_tokens * price.cache_read
        + usage.cache_write_tokens * price.cache_write
    ) / 1_000_000


class UsageRecord(BaseModel):
    ts: datetime
    provider: str
    model: str
    schema_name: str
    usage: Usage
    cost_usd: float | None


class BudgetExceeded(RuntimeError):
    def __init__(self, limit: str, totals: dict):
        self.limit = limit
        self.totals = totals
        super().__init__(f"budget exceeded ({limit}); spent so far: {totals}")


class RunMeter:
    def __init__(
        self,
        path: Path | str,
        *,
        max_usd: float | None = None,
        max_tokens: int | None = None,
    ):
        self.path = Path(path)
        self.max_usd = max_usd
        self.max_tokens = max_tokens
        self._records: list[UsageRecord] = list(self.load(self.path))

    @classmethod
    def load(cls, path: Path | str) -> list[UsageRecord]:
        path = Path(path)
        if not path.exists():
            return []
        return [
            UsageRecord.model_validate_json(line)
            for line in path.read_text().splitlines()
            if line.strip()
        ]

    def record(self, rec: UsageRecord) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as f:
            f.write(rec.model_dump_json() + "\n")
            f.flush()
            os.fsync(f.fileno())
        self._records.append(rec)

    def totals(self) -> dict:
        usage = Usage()
        cost = 0.0
        cost_known = True
        for rec in self._records:
            usage = Usage(
                input_tokens=usage.input_tokens + rec.usage.input_tokens,
                output_tokens=usage.output_tokens + rec.usage.output_tokens,
                cache_read_tokens=usage.cache_read_tokens + rec.usage.cache_read_tokens,
                cache_write_tokens=usage.cache_write_tokens + rec.usage.cache_write_tokens,
            )
            if rec.cost_usd is None:
                cost_known = False
            else:
                cost += rec.cost_usd
        return {
            "calls": len(self._records),
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cache_read_tokens": usage.cache_read_tokens,
            "cache_write_tokens": usage.cache_write_tokens,
            "total_tokens": usage.total_tokens,
            "cost_usd": round(cost, 6),
            "cost_complete": cost_known,
        }

    def check(self) -> None:
        totals = self.totals()
        if self.max_tokens is not None and totals["total_tokens"] >= self.max_tokens:
            raise BudgetExceeded(f"max_tokens={self.max_tokens}", totals)
        if self.max_usd is not None and totals["cost_usd"] >= self.max_usd:
            raise BudgetExceeded(f"max_usd=${self.max_usd}", totals)


class MeteredProvider:
    """LLMProvider wrapper: budget pre-check, then record what was spent.

    The pre-call check means an exhausted budget halts before the next
    dollar is spent; the post-call check surfaces the crossing promptly
    instead of one call late.
    """

    def __init__(
        self,
        inner: LLMProvider,
        meter: RunMeter,
        *,
        provider_name: str,
        model: str,
    ):
        self.inner = inner
        self.meter = meter
        self.provider_name = provider_name
        self.model = model
        self.last_usage: Usage | None = None

    def parse(
        self,
        *,
        system: str,
        prompt: str,
        schema: type[TModel],
        context: Sequence[BaseModel] = (),
    ) -> TModel:
        self.meter.check()
        out = self.inner.parse(system=system, prompt=prompt, schema=schema, context=context)
        usage = getattr(self.inner, "last_usage", None)
        self.last_usage = usage
        if usage is not None:
            self.meter.record(
                UsageRecord(
                    ts=datetime.now(timezone.utc),
                    provider=self.provider_name,
                    model=self.model,
                    schema_name=schema.__name__,
                    usage=usage,
                    cost_usd=estimate_cost(self.provider_name, self.model, usage),
                )
            )
            self.meter.check()
        return out

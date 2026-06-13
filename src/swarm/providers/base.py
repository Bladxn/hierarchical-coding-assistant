"""LLM provider protocol.

Providers return *drafts* as validated pydantic models. They refuse to
produce an ExperimentResult under any circumstances — generated text is
never evidence (the model itself also enforces this; see provenance.py).

Metering convention: after each parse() call a provider sets its
``last_usage`` attribute to a Usage for that call (or None when the
backend reports nothing, e.g. the scripted provider). MeteredProvider
reads it to record per-call token spend.
"""

from __future__ import annotations

from typing import Protocol, Sequence, TypeVar

from pydantic import BaseModel

TModel = TypeVar("TModel", bound=BaseModel)


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_read_tokens
            + self.cache_write_tokens
        )


class ProviderRefusal(RuntimeError):
    pass


def assert_safe_schema(schema: type[BaseModel]) -> None:
    from swarm.artifacts import ExperimentResult

    if issubclass(schema, ExperimentResult):
        raise ProviderRefusal(
            "providers never produce ExperimentResult: results come only from execution"
        )


class LLMProvider(Protocol):
    def parse(
        self,
        *,
        system: str,
        prompt: str,
        schema: type[TModel],
        context: Sequence[BaseModel] = (),
    ) -> TModel: ...

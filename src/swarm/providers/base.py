"""LLM provider protocol.

Providers return *drafts* as validated pydantic models. They refuse to
produce an ExperimentResult under any circumstances — generated text is
never evidence (the model itself also enforces this; see provenance.py).
"""

from __future__ import annotations

from typing import Protocol, Sequence, TypeVar

from pydantic import BaseModel

TModel = TypeVar("TModel", bound=BaseModel)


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

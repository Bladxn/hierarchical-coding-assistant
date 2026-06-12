"""Deterministic provider for tests and the offline demo.

Responses are canned per requested schema and consumed in order, so loop
behavior is fully reproducible without a network or an API key.
"""

from __future__ import annotations

from collections import deque
from typing import Sequence

from pydantic import BaseModel

from swarm.providers.base import TModel, Usage, assert_safe_schema


class ScriptExhausted(RuntimeError):
    pass


class ScriptedProvider:
    def __init__(self, script: dict[type[BaseModel], list[BaseModel]]):
        self._script: dict[type[BaseModel], deque[BaseModel]] = {
            schema: deque(responses) for schema, responses in script.items()
        }
        self.calls: list[tuple[type[BaseModel], str]] = []
        self.last_usage: Usage | None = None

    def parse(
        self,
        *,
        system: str,
        prompt: str,
        schema: type[TModel],
        context: Sequence[BaseModel] = (),
    ) -> TModel:
        assert_safe_schema(schema)
        self.calls.append((schema, prompt))
        queue = self._script.get(schema)
        if not queue:
            raise ScriptExhausted(
                f"no scripted response left for {schema.__name__}; prompt was:\n{prompt[:500]}"
            )
        response = queue.popleft()
        if not isinstance(response, schema):
            raise TypeError(
                f"scripted response {type(response).__name__} does not match {schema.__name__}"
            )
        self.last_usage = Usage()  # offline: zero tokens, zero cost
        return response

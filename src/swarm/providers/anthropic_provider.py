"""Real LLM provider backed by the Anthropic API.

Uses ``client.messages.parse()`` with pydantic structured outputs and
adaptive thinking on claude-opus-4-8. Requires ANTHROPIC_API_KEY (loaded
via dotenv); construction fails fast without one unless a client is
injected (as the offline unit tests do).
"""

from __future__ import annotations

import os
from typing import Sequence

from dotenv import load_dotenv
from pydantic import BaseModel

from swarm.providers.base import ProviderRefusal, TModel, assert_safe_schema

DEFAULT_MODEL = "claude-opus-4-8"


class AnthropicProvider:
    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        max_tokens: int = 16000,
        client=None,
    ):
        self.model = model
        self.max_tokens = max_tokens
        if client is None:
            load_dotenv()
            if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
                raise ProviderRefusal(
                    "no ANTHROPIC_API_KEY available; use the scripted provider "
                    "(--provider scripted / `swarm demo`) for offline runs"
                )
            import anthropic

            client = anthropic.Anthropic()
        self._client = client

    def parse(
        self,
        *,
        system: str,
        prompt: str,
        schema: type[TModel],
        context: Sequence[BaseModel] = (),
    ) -> TModel:
        assert_safe_schema(schema)
        content = prompt
        if context:
            blocks = "\n\n".join(
                f"<artifact kind=\"{type(m).__name__}\">\n{m.model_dump_json(indent=2)}\n</artifact>"
                for m in context
            )
            content = f"{prompt}\n\nLedger context:\n{blocks}"
        response = self._client.messages.parse(
            model=self.model,
            max_tokens=self.max_tokens,
            thinking={"type": "adaptive"},
            system=system,
            messages=[{"role": "user", "content": content}],
            output_format=schema,
        )
        return response.parsed_output

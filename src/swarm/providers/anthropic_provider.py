"""Real LLM provider backed by the Anthropic API.

Uses ``client.messages.parse()`` with pydantic structured outputs and
adaptive thinking on claude-opus-4-8. Requires ANTHROPIC_API_KEY (loaded
via dotenv); construction fails fast without one unless a client is
injected (as the offline unit tests do).

Prompt caching: the system prompt is sent as a cache-marked block, and
large ledger-context blocks are placed *before* the variable prompt and
cache-marked too, so the stable prefix is reused across the loop's calls.
Transient API errors retry with full-jitter backoff.
"""

from __future__ import annotations

import os
from typing import Sequence

from dotenv import load_dotenv
from pydantic import BaseModel

from swarm.providers.base import ProviderRefusal, TModel, Usage, assert_safe_schema
from swarm.providers.retry import call_with_retries

DEFAULT_MODEL = "claude-opus-4-8"

# Below the model's minimum cacheable prefix a cache_control marker is a
# silent no-op, so only mark context blocks with a realistic shot at the
# ~4096-token (Opus) threshold. The system block is marked regardless:
# markers on short blocks are harmless.
_CACHE_MIN_CHARS = 8000


class AnthropicProvider:
    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        max_tokens: int = 16000,
        client=None,
        enable_caching: bool = True,
        sleep=None,
    ):
        self.model = model
        self.max_tokens = max_tokens
        self.enable_caching = enable_caching
        self.last_usage: Usage | None = None
        self._sleep = sleep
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

    def _retryable(self) -> tuple[type[Exception], ...]:
        try:
            import anthropic
        except ImportError:  # offline stub path: status_code fallback still applies
            return ()
        return (
            anthropic.RateLimitError,
            anthropic.APITimeoutError,
            anthropic.APIConnectionError,
            anthropic.InternalServerError,
        )

    def parse(
        self,
        *,
        system: str,
        prompt: str,
        schema: type[TModel],
        context: Sequence[BaseModel] = (),
    ) -> TModel:
        assert_safe_schema(schema)
        system_param: object = system
        content: object = prompt
        if self.enable_caching:
            system_param = [
                {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
            ]
        if context:
            blocks = "\n\n".join(
                f"<artifact kind=\"{type(m).__name__}\">\n{m.model_dump_json(indent=2)}\n</artifact>"
                for m in context
            )
            context_text = f"Ledger context:\n{blocks}"
            if self.enable_caching and len(context_text) >= _CACHE_MIN_CHARS:
                # stable context first, cache-marked; the variable prompt after
                content = [
                    {
                        "type": "text",
                        "text": context_text,
                        "cache_control": {"type": "ephemeral"},
                    },
                    {"type": "text", "text": prompt},
                ]
            else:
                content = f"{context_text}\n\n{prompt}"

        kwargs = {}
        if self._sleep is not None:
            kwargs["sleep"] = self._sleep
        response = call_with_retries(
            lambda: self._client.messages.parse(
                model=self.model,
                max_tokens=self.max_tokens,
                thinking={"type": "adaptive"},
                system=system_param,
                messages=[{"role": "user", "content": content}],
                output_format=schema,
            ),
            retryable=self._retryable(),
            **kwargs,
        )
        usage = getattr(response, "usage", None)
        if usage is not None:
            self.last_usage = Usage(
                input_tokens=getattr(usage, "input_tokens", 0) or 0,
                output_tokens=getattr(usage, "output_tokens", 0) or 0,
                cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
                cache_write_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
            )
        else:
            self.last_usage = None
        return response.parsed_output

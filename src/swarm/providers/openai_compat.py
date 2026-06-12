"""Provider for OpenAI-compatible chat-completions APIs.

One class covers OpenAI itself, DeepSeek, Gemini's OpenAI-compat endpoint,
and local servers (Ollama, vLLM, LM Studio) via the openai SDK's
``base_url`` override.

Structured output comes in two modes:
- ``"parse"``: ``chat.completions.parse(response_format=schema)`` for
  backends with native json_schema support.
- ``"json_object"``: the schema is embedded in the system message and the
  reply validated with pydantic; on a validation error the provider
  re-prompts with the error text a bounded number of times, then refuses.
  This is the path for DeepSeek and weaker local models.
"""

from __future__ import annotations

import json
from typing import Literal, Sequence

from pydantic import BaseModel, ValidationError

from swarm.providers.base import ProviderRefusal, TModel, Usage, assert_safe_schema
from swarm.providers.retry import call_with_retries


def _context_block(context: Sequence[BaseModel]) -> str:
    blocks = "\n\n".join(
        f"<artifact kind=\"{type(m).__name__}\">\n{m.model_dump_json(indent=2)}\n</artifact>"
        for m in context
    )
    return f"Ledger context:\n{blocks}"


class OpenAICompatProvider:
    def __init__(
        self,
        *,
        provider_name: str,
        model: str,
        api_key: str,
        base_url: str | None = None,
        structured_mode: Literal["parse", "json_object"] = "parse",
        max_tokens: int = 16000,
        client=None,
        max_repair_attempts: int = 2,
        sleep=None,
    ):
        self.provider_name = provider_name
        self.model = model
        self.structured_mode = structured_mode
        self.max_tokens = max_tokens
        self.max_repair_attempts = max_repair_attempts
        self.last_usage: Usage | None = None
        self._sleep = sleep
        if client is None:
            if not api_key:
                raise ProviderRefusal(
                    f"no API key for provider {provider_name!r}; set its key "
                    "(see .env.example) or use --provider scripted"
                )
            from openai import OpenAI

            client = OpenAI(api_key=api_key, base_url=base_url)
        self._client = client

    def _retryable(self) -> tuple[type[Exception], ...]:
        try:
            import openai
        except ImportError:
            return ()
        return (
            openai.RateLimitError,
            openai.APITimeoutError,
            openai.APIConnectionError,
            openai.InternalServerError,
        )

    def _call(self, fn):
        kwargs = {}
        if self._sleep is not None:
            kwargs["sleep"] = self._sleep
        return call_with_retries(fn, retryable=self._retryable(), **kwargs)

    def _capture_usage(self, completion) -> None:
        usage = getattr(completion, "usage", None)
        if usage is None:
            self.last_usage = None
            return
        details = getattr(usage, "prompt_tokens_details", None)
        cached = getattr(details, "cached_tokens", 0) or 0 if details else 0
        self.last_usage = Usage(
            input_tokens=max((getattr(usage, "prompt_tokens", 0) or 0) - cached, 0),
            output_tokens=getattr(usage, "completion_tokens", 0) or 0,
            cache_read_tokens=cached,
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
        content = prompt
        if context:
            content = f"{_context_block(context)}\n\n{prompt}"
        if self.structured_mode == "parse":
            return self._parse_native(system, content, schema)
        return self._parse_json_object(system, content, schema)

    def _parse_native(self, system: str, content: str, schema: type[TModel]) -> TModel:
        completion = self._call(
            lambda: self._client.chat.completions.parse(
                model=self.model,
                max_completion_tokens=self.max_tokens,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": content},
                ],
                response_format=schema,
            )
        )
        self._capture_usage(completion)
        parsed = completion.choices[0].message.parsed
        if parsed is None:
            raise ProviderRefusal(
                f"{self.provider_name} returned no parsed {schema.__name__} "
                f"(refusal: {completion.choices[0].message.refusal!r})"
            )
        return parsed

    def _parse_json_object(self, system: str, content: str, schema: type[TModel]) -> TModel:
        schema_json = json.dumps(schema.model_json_schema(), indent=2)
        system_with_schema = (
            f"{system}\n\n"
            "Respond with a single JSON object (no prose, no markdown fences) "
            f"that validates against this JSON schema:\n{schema_json}"
        )
        messages = [
            {"role": "system", "content": system_with_schema},
            {"role": "user", "content": content},
        ]
        last_error: ValidationError | None = None
        for _ in range(1 + self.max_repair_attempts):
            completion = self._call(
                lambda: self._client.chat.completions.create(
                    model=self.model,
                    max_completion_tokens=self.max_tokens,
                    messages=messages,
                    response_format={"type": "json_object"},
                )
            )
            self._capture_usage(completion)
            raw = completion.choices[0].message.content or ""
            try:
                return schema.model_validate_json(raw)
            except ValidationError as err:
                last_error = err
                messages = messages + [
                    {"role": "assistant", "content": raw},
                    {
                        "role": "user",
                        "content": (
                            "That JSON failed validation with the following errors. "
                            f"Return a corrected JSON object only.\n{err}"
                        ),
                    },
                ]
        raise ProviderRefusal(
            f"{self.provider_name} could not produce a valid {schema.__name__} "
            f"after {self.max_repair_attempts} repair attempt(s): {last_error}"
        )

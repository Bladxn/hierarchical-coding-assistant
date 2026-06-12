"""Provider registry: presets, key resolution, and construction.

One table maps a provider name to its API-key env var, endpoint, default
model, and structured-output mode. Keys load from the process env, a
project .env (existing behavior), and ~/.swarm/.env — the file the
dashboard's settings page writes (chmod 600). Key *values* never leave
os.environ: status queries return only set/unset plus a masked hint.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from swarm.providers.base import LLMProvider, ProviderRefusal

SWARM_ENV_FILE = Path("~/.swarm/.env").expanduser()


@dataclass(frozen=True)
class ProviderPreset:
    name: str
    kind: str  # "anthropic" | "openai_compat" | "scripted"
    api_key_env: str  # "" => no key needed (local servers, scripted)
    base_url: str | None = None
    base_url_env: str | None = None
    default_model: str = ""
    structured_mode: str = "parse"
    local: bool = False


PRESETS: dict[str, ProviderPreset] = {
    "anthropic": ProviderPreset(
        name="anthropic",
        kind="anthropic",
        api_key_env="ANTHROPIC_API_KEY",
        default_model="claude-opus-4-8",
    ),
    "openai": ProviderPreset(
        name="openai",
        kind="openai_compat",
        api_key_env="OPENAI_API_KEY",
        default_model="gpt-5",
    ),
    "deepseek": ProviderPreset(
        name="deepseek",
        kind="openai_compat",
        api_key_env="DEEPSEEK_API_KEY",
        base_url="https://api.deepseek.com/v1",
        default_model="deepseek-chat",
        structured_mode="json_object",
    ),
    "gemini": ProviderPreset(
        name="gemini",
        kind="openai_compat",
        api_key_env="GEMINI_API_KEY",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        default_model="gemini-2.5-pro",
    ),
    "ollama": ProviderPreset(
        name="ollama",
        kind="openai_compat",
        api_key_env="",
        base_url="http://localhost:11434/v1",
        base_url_env="OLLAMA_BASE_URL",
        default_model="qwen3",
        local=True,
    ),
    "vllm": ProviderPreset(
        name="vllm",
        kind="openai_compat",
        api_key_env="",
        base_url="http://localhost:8000/v1",
        base_url_env="VLLM_BASE_URL",
        default_model="",
        local=True,
    ),
    "lmstudio": ProviderPreset(
        name="lmstudio",
        kind="openai_compat",
        api_key_env="",
        base_url="http://localhost:1234/v1",
        base_url_env="LMSTUDIO_BASE_URL",
        default_model="",
        local=True,
    ),
    "scripted": ProviderPreset(
        name="scripted",
        kind="scripted",
        api_key_env="",
        default_model="scripted",
    ),
}


def load_env() -> None:
    """Project .env first (existing behavior), then ~/.swarm/.env.

    Neither overrides variables already set in the process environment.
    """
    load_dotenv()
    if SWARM_ENV_FILE.exists():
        load_dotenv(SWARM_ENV_FILE, override=False)


def _key_for(preset: ProviderPreset) -> str:
    if not preset.api_key_env:
        return ""
    return os.environ.get(preset.api_key_env, "")


def _base_url_for(preset: ProviderPreset) -> str | None:
    if preset.base_url_env and os.environ.get(preset.base_url_env):
        return os.environ[preset.base_url_env]
    return preset.base_url


def key_hint(value: str) -> str:
    """Masked tail for display — never the value itself."""
    return f"…{value[-4:]}" if len(value) >= 8 else "set"


def provider_status() -> dict[str, dict]:
    """For the CLI and dashboard: which providers are ready, never the keys."""
    load_env()
    status: dict[str, dict] = {}
    for name, preset in PRESETS.items():
        key = _key_for(preset)
        status[name] = {
            "default_model": preset.default_model,
            "local": preset.local,
            "key_env": preset.api_key_env,
            "needs_key": bool(preset.api_key_env),
            "key_set": bool(key) or not preset.api_key_env,
            "key_hint": key_hint(key) if key else "",
            "base_url": _base_url_for(preset),
        }
    return status


def build_provider(name: str, model: str | None = None) -> LLMProvider:
    preset = PRESETS.get(name)
    if preset is None:
        raise ProviderRefusal(
            f"unknown provider {name!r}; choose from: {', '.join(sorted(PRESETS))}"
        )
    load_env()
    model = model or preset.default_model
    if preset.kind == "scripted":
        from swarm.demo import scripted_scenario

        return scripted_scenario()
    if preset.kind == "anthropic":
        from swarm.providers.anthropic_provider import AnthropicProvider

        return AnthropicProvider(model=model)
    if not model:
        raise ProviderRefusal(
            f"provider {name!r} has no default model; pass --model (the name "
            "of the model your local server is serving)"
        )
    key = _key_for(preset)
    if preset.api_key_env and not key:
        raise ProviderRefusal(
            f"no {preset.api_key_env} available for provider {name!r}; set it "
            "in the environment, a .env file, or the dashboard settings page"
        )
    from swarm.providers.openai_compat import OpenAICompatProvider

    return OpenAICompatProvider(
        provider_name=name,
        model=model,
        api_key=key or "local",
        base_url=_base_url_for(preset),
        structured_mode=preset.structured_mode,  # type: ignore[arg-type]
    )


def resolve_auto() -> str:
    """First configured provider, anthropic preferred; refuses when none."""
    load_env()
    order = ["anthropic", "openai", "deepseek", "gemini"]
    if os.environ.get("ANTHROPIC_AUTH_TOKEN"):  # AnthropicProvider accepts either
        return "anthropic"
    for name in order:
        if _key_for(PRESETS[name]):
            return name
    raise ProviderRefusal(
        "no provider API key configured (checked: "
        + ", ".join(PRESETS[n].api_key_env for n in order)
        + "); set one, or use `swarm demo` / --provider scripted to run offline, "
        "or name a local provider explicitly (--provider ollama|vllm|lmstudio)"
    )

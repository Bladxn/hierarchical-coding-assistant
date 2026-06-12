import pytest

from swarm.providers import registry
from swarm.providers.base import ProviderRefusal
from swarm.providers.openai_compat import OpenAICompatProvider
from swarm.providers.scripted import ScriptedProvider

ALL_KEY_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY",
                "DEEPSEEK_API_KEY", "GEMINI_API_KEY")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for var in ALL_KEY_VARS:
        monkeypatch.delenv(var, raising=False)
    # keep tests away from any real ~/.swarm/.env
    monkeypatch.setattr(registry, "SWARM_ENV_FILE", tmp_path / "swarm.env")


def test_presets_cover_requested_providers():
    assert {"anthropic", "openai", "deepseek", "gemini", "ollama", "vllm",
            "lmstudio", "scripted"} <= set(registry.PRESETS)


def test_build_scripted():
    assert isinstance(registry.build_provider("scripted"), ScriptedProvider)


def test_build_unknown_provider_refuses():
    with pytest.raises(ProviderRefusal, match="unknown provider"):
        registry.build_provider("nonsense")


def test_build_openai_compat_without_key_refuses():
    with pytest.raises(ProviderRefusal, match="DEEPSEEK_API_KEY"):
        registry.build_provider("deepseek")


def test_build_deepseek_with_key(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-1234")
    provider = registry.build_provider("deepseek")
    assert isinstance(provider, OpenAICompatProvider)
    assert provider.structured_mode == "json_object"  # no native json_schema there
    assert provider.model == "deepseek-chat"


def test_build_local_provider_needs_model_when_no_default():
    with pytest.raises(ProviderRefusal, match="--model"):
        registry.build_provider("vllm")
    provider = registry.build_provider("vllm", model="my-local-model")
    assert isinstance(provider, OpenAICompatProvider)
    assert provider.model == "my-local-model"


def test_base_url_env_override(monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://gpu-box:11434/v1")
    provider = registry.build_provider("ollama", model="qwen3")
    # the configured client carries the override
    assert "gpu-box" in str(provider._client.base_url)


def test_swarm_env_file_is_loaded(monkeypatch, tmp_path):
    env_file = tmp_path / "swarm.env"
    env_file.write_text("DEEPSEEK_API_KEY=sk-from-file-9999\n")
    monkeypatch.setattr(registry, "SWARM_ENV_FILE", env_file)
    registry.load_env()
    status = registry.provider_status()
    assert status["deepseek"]["key_set"] is True
    assert status["deepseek"]["key_hint"] == "…9999"


def test_provider_status_never_contains_key_values(monkeypatch):
    secret = "sk-supersecretvalue-abcd"
    monkeypatch.setenv("OPENAI_API_KEY", secret)
    status = registry.provider_status()
    assert secret not in str(status)
    assert status["openai"]["key_hint"] == "…abcd"


def test_resolve_auto_prefers_anthropic(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-xxxx1234")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-oai-xxxx1234")
    assert registry.resolve_auto() == "anthropic"


def test_resolve_auto_falls_through(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-ds-xxxx1234")
    assert registry.resolve_auto() == "deepseek"


def test_resolve_auto_refuses_with_no_keys():
    with pytest.raises(ProviderRefusal, match="no provider API key"):
        registry.resolve_auto()

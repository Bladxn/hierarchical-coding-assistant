import pytest
from pydantic import ValidationError

from swarm.execution.envspec import EnvSpec


def test_default_spec_hash_is_stable():
    """Docker image tags and prereg hashes key off this; the validator must
    not shift the content hash of existing specs."""
    assert EnvSpec().content_hash() == EnvSpec().content_hash()
    assert (
        EnvSpec(timeout_s=60).content_hash()
        == EnvSpec(env={}, timeout_s=60).content_hash()
    )


def test_benign_env_accepted():
    spec = EnvSpec(env={"FOO": "bar", "MY_FLAG_2": "1"})
    assert spec.env["FOO"] == "bar"


@pytest.mark.parametrize(
    "key",
    ["LD_PRELOAD", "DYLD_INSERT_LIBRARIES", "PATH", "PYTHONPATH", "PYTHONHOME",
     "PYTHONSTARTUP", "BASH_ENV", "ENV", "PROMPT_COMMAND", "GIT_DIR", "IFS"],
)
def test_dangerous_keys_rejected(key):
    with pytest.raises(ValidationError, match="denylisted"):
        EnvSpec(env={key: "x"})


@pytest.mark.parametrize("key", ["lowercase", "1STARTS_WITH_DIGIT", "HAS-DASH", "HAS SPACE", ""])
def test_malformed_keys_rejected(key):
    with pytest.raises(ValidationError, match="invalid"):
        EnvSpec(env={key: "x"})


def test_oversized_value_rejected():
    with pytest.raises(ValidationError, match="exceeds"):
        EnvSpec(env={"FOO": "x" * 5000})


@pytest.mark.parametrize("value", ["has\nnewline", "has\x00nul", "has\rcr"])
def test_control_chars_rejected(value):
    with pytest.raises(ValidationError, match="NUL or newline"):
        EnvSpec(env={"FOO": value})

"""EnvSpec: the pinned identity of an execution environment.

A preregistration commits to an EnvSpec; its content hash names the
environment, so identical specs share cached resources (e.g. Docker image
tags) and a changed environment is a different experiment.

``env`` is validated defensively: loader-control variables (LD_*, PATH,
PYTHONPATH, ...) would let a preregistration smuggle code into the
runner's child processes, so they are rejected at construction. The
validator adds no fields, so content hashes of existing specs are
unchanged (pinned by test).
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

from swarm.hashing import content_hash

_KEY_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_DENY_EXACT = frozenset(
    {"PATH", "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONEXECUTABLE",
     "BASH_ENV", "ENV", "PROMPT_COMMAND", "IFS", "SHELL", "HOME", "TMPDIR"}
)
_DENY_PREFIXES = ("LD_", "DYLD_", "GIT_")
_MAX_VALUE_LEN = 4096


class EnvSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    runner: Literal["subprocess", "docker"] = "subprocess"
    python: str = "3.11"
    image: str | None = None  # docker only; default derived from `python`
    env: dict[str, str] = {}  # extra environment variables for the run
    timeout_s: int = 120

    @field_validator("env")
    @classmethod
    def _safe_env(cls, env: dict[str, str]) -> dict[str, str]:
        for key, value in env.items():
            if not _KEY_PATTERN.match(key):
                raise ValueError(
                    f"env var name {key!r} is invalid (must match {_KEY_PATTERN.pattern})"
                )
            if key in _DENY_EXACT or key.startswith(_DENY_PREFIXES):
                raise ValueError(
                    f"env var {key!r} is denylisted: it can alter loader/interpreter "
                    "behavior and would break experiment hermeticity"
                )
            if len(value) > _MAX_VALUE_LEN:
                raise ValueError(f"env var {key!r} value exceeds {_MAX_VALUE_LEN} chars")
            if "\x00" in value or "\n" in value or "\r" in value:
                raise ValueError(f"env var {key!r} value contains NUL or newline")
        return env

    def content_hash(self) -> str:
        return content_hash(self)

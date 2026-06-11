"""EnvSpec: the pinned identity of an execution environment.

A preregistration commits to an EnvSpec; its content hash names the
environment, so identical specs share cached resources (e.g. Docker image
tags) and a changed environment is a different experiment.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from swarm.hashing import content_hash


class EnvSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    runner: Literal["subprocess", "docker"] = "subprocess"
    python: str = "3.11"
    image: str | None = None  # docker only; default derived from `python`
    env: dict[str, str] = {}  # extra environment variables for the run
    timeout_s: int = 120

    def content_hash(self) -> str:
        return content_hash(self)

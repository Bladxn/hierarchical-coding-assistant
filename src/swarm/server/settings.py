"""Provider key storage for the dashboard.

Keys live in ~/.swarm/.env (0600), written atomically. The API surface
only ever reports set/unset plus a masked tail — key values never appear
in responses or logs. Accepted variable names are exactly the registry's
known key/base-url env vars; everything else is rejected.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from swarm.providers.registry import PRESETS


def allowed_env_vars() -> set[str]:
    names: set[str] = set()
    for preset in PRESETS.values():
        if preset.api_key_env:
            names.add(preset.api_key_env)
        if preset.base_url_env:
            names.add(preset.base_url_env)
    return names


def _parse_env_file(env_file: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_file.exists():
        return values
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def store_keys(env_file: Path, updates: dict[str, str]) -> None:
    """Merge `updates` into the env file; empty value deletes the entry."""
    allowed = allowed_env_vars()
    for name, value in updates.items():
        if name not in allowed:
            raise ValueError(f"unknown setting {name!r}; allowed: {sorted(allowed)}")
        if "\n" in value or "\r" in value or "\x00" in value:
            raise ValueError(f"value for {name!r} contains control characters")

    values = _parse_env_file(env_file)
    for name, value in updates.items():
        if value:
            values[name] = value
        else:
            values.pop(name, None)

    env_file.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(f"{k}={v}\n" for k, v in sorted(values.items()))
    fd, tmp = tempfile.mkstemp(dir=env_file.parent, prefix=".env-")
    try:
        os.write(fd, body.encode())
        os.fsync(fd)
    finally:
        os.close(fd)
    os.chmod(tmp, 0o600)
    os.replace(tmp, env_file)

    # make new values visible to this process immediately: load_dotenv with
    # override=False would keep any stale value loaded earlier
    for name, value in updates.items():
        if value:
            os.environ[name] = value
        else:
            os.environ.pop(name, None)

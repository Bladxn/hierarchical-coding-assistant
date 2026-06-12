"""Canonical content hashing for ledger artifacts.

Artifact identity is the SHA-256 of the artifact's canonical JSON form
(sorted keys, no insignificant whitespace). Everything that depends on
immutability — artifact ids, the ledger hash chain, the preregistration
tripwire, EnvSpec identity — routes through these two functions.
"""

from __future__ import annotations

import hashlib
import json

from pydantic import BaseModel


def canonical_json(model: BaseModel) -> str:
    """Serialize a model to canonical JSON: sorted keys, compact separators."""
    return json.dumps(
        model.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    )


def content_hash(model: BaseModel) -> str:
    """SHA-256 hex digest of the model's canonical JSON form."""
    return hashlib.sha256(canonical_json(model).encode("utf-8")).hexdigest()


def sha256_text(text: str) -> str:
    """SHA-256 hex digest of arbitrary text (e.g. captured stdout)."""
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()

"""Artifact identifiers, minted from content hashes.

Because the id *is* (a prefix of) the content hash, immutability is
structural: mutating an artifact yields a different artifact with a
different id, never a changed one.
"""

from __future__ import annotations

from typing import NewType

ArtifactId = NewType("ArtifactId", str)

# kind -> id prefix
KIND_PREFIXES: dict[str, str] = {
    "mandate": "mnd",
    "observation": "obs",
    "hypothesis": "hyp",
    "preregistration": "pre",
    "patch": "pat",
    "experiment_result": "res",
    "attack": "att",
    "claim": "clm",
    "retraction": "ret",
    "metaphysics": "mta",
}


def mint_id(kind: str, content_hash: str) -> ArtifactId:
    prefix = KIND_PREFIXES[kind]
    return ArtifactId(f"{prefix}-{content_hash[:16]}")

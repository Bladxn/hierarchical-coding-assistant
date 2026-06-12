"""The append-only ledger: the swarm's shared memory.

Artifacts are stored as JSONL envelopes carrying a tamper-evident hash
chain. There is deliberately no update or delete API — supersession is
expressed by appending (e.g. a Retraction). The ledger also enforces the
at-rest half of the "results only from execution" rule: an
ExperimentResult is accepted only with a valid HMAC signature from a
runner holding this ledger's key.
"""

from __future__ import annotations

import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from swarm.artifacts import (
    ARTIFACT_ADAPTER,
    Artifact,
    Attack,
    Claim,
    ExperimentResult,
    Hypothesis,
    Mandate,
    MetaphysicsTicket,
    Observation,
    Preregistration,
    Retraction,
)
from swarm.execution.provenance import (
    Signer,
    UnsignedResultError,
    from_ledger_scope,
    generate_key,
)
from swarm.hashing import content_hash
from swarm.ids import ArtifactId, mint_id

GENESIS_HASH = "0" * 64

T = TypeVar("T", bound=BaseModel)


class LedgerTamperedError(Exception):
    """The event chain does not verify — the ledger was edited out of band."""


class ArtifactTooLargeError(ValueError):
    """The artifact's serialized payload exceeds the ledger's size cap."""


class Envelope(BaseModel):
    seq: int
    ts: datetime
    artifact_id: str
    kind: str
    content_hash: str
    prev_hash: str
    chain_hash: str
    payload: dict


def _chain_hash(prev_hash: str, content_hash_: str) -> str:
    return hashlib.sha256((prev_hash + content_hash_).encode()).hexdigest()


class Ledger:
    def __init__(self, path: Path | str, *, max_artifact_bytes: int = 512 * 1024):
        self.path = Path(path)
        self.max_artifact_bytes = max_artifact_bytes
        self.path.mkdir(parents=True, exist_ok=True)
        self._events_file = self.path / "events.jsonl"
        self._key_file = self.path / "key"
        self._key = self._load_or_create_key()
        self._events: list[Envelope] = []
        self._index: dict[str, Envelope] = {}
        self._cache: dict[str, Artifact] = {}
        self._load()

    # -- key / signer ------------------------------------------------------

    def _load_or_create_key(self) -> bytes:
        if self._key_file.exists():
            return bytes.fromhex(self._key_file.read_text().strip())
        key = generate_key()
        self._key_file.write_text(key.hex())
        os.chmod(self._key_file, 0o600)
        return key

    def signer(self) -> Signer:
        """The signing capability. Wiring code hands this to runners only."""
        return Signer(self._key)

    # -- persistence -------------------------------------------------------

    def _load(self) -> None:
        if not self._events_file.exists():
            return
        prev = GENESIS_HASH
        for line in self._events_file.read_text().splitlines():
            if not line.strip():
                continue
            env = Envelope.model_validate_json(line)
            if env.prev_hash != prev or env.chain_hash != _chain_hash(
                prev, env.content_hash
            ):
                raise LedgerTamperedError(
                    f"chain break at seq={env.seq} ({env.artifact_id})"
                )
            prev = env.chain_hash
            self._events.append(env)
            self._index[env.artifact_id] = env

    def append(self, artifact: Artifact) -> ArtifactId:
        chash = content_hash(artifact)
        artifact_id = mint_id(artifact.kind, chash)
        if artifact_id in self._index:
            return ArtifactId(artifact_id)  # content-addressed: idempotent
        payload_bytes = len(artifact.model_dump_json().encode())
        if payload_bytes > self.max_artifact_bytes:
            # rejected before any write, so the chain never carries it
            raise ArtifactTooLargeError(
                f"{artifact.kind} payload is {payload_bytes} bytes "
                f"(cap: {self.max_artifact_bytes}); truncate evidence/edits first"
            )
        if isinstance(artifact, ExperimentResult):
            if not self.signer().verify(artifact):
                raise UnsignedResultError(
                    f"result {artifact_id} carries no valid execution proof "
                    "signature for this ledger"
                )
        prev = self._events[-1].chain_hash if self._events else GENESIS_HASH
        env = Envelope(
            seq=len(self._events),
            ts=datetime.now(timezone.utc),
            artifact_id=artifact_id,
            kind=artifact.kind,
            content_hash=chash,
            prev_hash=prev,
            chain_hash=_chain_hash(prev, chash),
            payload=artifact.model_dump(mode="json"),
        )
        with self._events_file.open("a") as f:
            f.write(env.model_dump_json() + "\n")
            f.flush()
            os.fsync(f.fileno())
        self._events.append(env)
        self._index[env.artifact_id] = env
        self._cache[env.artifact_id] = artifact
        return ArtifactId(artifact_id)

    # -- reads -------------------------------------------------------------

    def get(self, artifact_id: ArtifactId | str) -> Artifact:
        if artifact_id in self._cache:
            return self._cache[artifact_id]
        env = self._index[artifact_id]  # KeyError surfaces missing ids
        with from_ledger_scope():
            artifact = ARTIFACT_ADAPTER.validate_python(env.payload)
        if content_hash(artifact) != env.content_hash:
            raise LedgerTamperedError(f"payload hash mismatch for {artifact_id}")
        self._cache[artifact_id] = artifact
        return artifact

    def __contains__(self, artifact_id: object) -> bool:
        return artifact_id in self._index

    def all(self, kind: type[T] | None = None) -> list:
        artifacts = [self.get(env.artifact_id) for env in self._events]
        if kind is None:
            return artifacts
        return [a for a in artifacts if isinstance(a, kind)]

    def verify_chain(self) -> bool:
        prev = GENESIS_HASH
        for env in self._events:
            if env.prev_hash != prev or env.chain_hash != _chain_hash(
                prev, env.content_hash
            ):
                raise LedgerTamperedError(f"chain break at seq={env.seq}")
            prev = env.chain_hash
        return True

    def trail(self) -> list[Envelope]:
        return list(self._events)

    def view(self) -> "LedgerView":
        return LedgerView(self)


class LedgerView:
    """Read-only typed queries — what graph nodes and functions consume."""

    def __init__(self, ledger: Ledger):
        self._ledger = ledger

    def get(self, artifact_id: ArtifactId | str) -> Artifact:
        return self._ledger.get(artifact_id)

    def __contains__(self, artifact_id: object) -> bool:
        return artifact_id in self._ledger

    def mandate(self) -> Mandate:
        mandates = self._ledger.all(Mandate)
        if not mandates:
            raise LookupError("no mandate filed in this ledger")
        return mandates[0]

    def observations(self) -> list[Observation]:
        return self._ledger.all(Observation)

    def hypotheses(self) -> list[Hypothesis]:
        return self._ledger.all(Hypothesis)

    def falsified_hypothesis_ids(self) -> set[str]:
        falsified: set[str] = set()
        for result in self._ledger.all(ExperimentResult):
            if result.verdict == "falsified" and result.replication_of is None:
                prereg = self._ledger.get(result.preregistration)
                falsified.add(prereg.hypothesis)
        return falsified

    def tested_hypothesis_ids(self) -> set[str]:
        tested: set[str] = set()
        for result in self._ledger.all(ExperimentResult):
            if result.replication_of is None:
                prereg = self._ledger.get(result.preregistration)
                tested.add(prereg.hypothesis)
        return tested

    def open_hypotheses(self) -> list[Hypothesis]:
        falsified = self.falsified_hypothesis_ids()
        return [h for h in self.hypotheses() if h.artifact_id not in falsified]

    def untried_hypotheses(self) -> list[Hypothesis]:
        tested = self.tested_hypothesis_ids()
        return [h for h in self.open_hypotheses() if h.artifact_id not in tested]

    def prereg_for(self, hypothesis_id: ArtifactId | str) -> Preregistration | None:
        preregs = [
            p
            for p in self._ledger.all(Preregistration)
            if p.hypothesis == hypothesis_id
        ]
        return preregs[-1] if preregs else None

    def results_for(self, prereg_id: ArtifactId | str) -> list[ExperimentResult]:
        return [
            r
            for r in self._ledger.all(ExperimentResult)
            if r.preregistration == prereg_id and r.replication_of is None
        ]

    def replications_of(self, result_id: ArtifactId | str) -> list[ExperimentResult]:
        return [
            r
            for r in self._ledger.all(ExperimentResult)
            if r.replication_of == result_id
        ]

    def attacks_on(self, target_id: ArtifactId | str) -> list[Attack]:
        return [a for a in self._ledger.all(Attack) if a.target == target_id]

    def blocked_attacks(self) -> list[Attack]:
        return [a for a in self._ledger.all(Attack) if a.verdict == "blocked"]

    def claim_for(self, result_id: ArtifactId | str) -> Claim | None:
        claims = [c for c in self._ledger.all(Claim) if c.result == result_id]
        return claims[-1] if claims else None

    def retraction_of(self, result_id: ArtifactId | str) -> Retraction | None:
        rets = [r for r in self._ledger.all(Retraction) if r.retracts == result_id]
        return rets[-1] if rets else None

    def metaphysics_for(self, result_id: ArtifactId | str) -> MetaphysicsTicket | None:
        tickets = [
            t for t in self._ledger.all(MetaphysicsTicket) if t.result == result_id
        ]
        return tickets[-1] if tickets else None

    def trail(self) -> list[Envelope]:
        return self._ledger.trail()

"""Enforcement of the rule: results are produced only by execution.

Two gates, two threat models:

1. In-process construction guard: ``ExperimentResult`` refuses to validate
   unless the current context is a trusted scope — either ``runner_scope()``
   (entered only by runners around real subprocess execution) or
   ``from_ledger_scope()`` (entered only by the ledger while re-validating
   artifacts it already accepted).

2. At-rest signature: runners HMAC-sign each result with a key held by the
   ledger; ``Ledger.append`` verifies the signature before accepting. Even
   code that defeats the in-process guard cannot get a forged result *into
   the ledger* — and the ledger is the only thing the loop reads.

Residual trust boundary: same-process Python can always reach into
internals (e.g. ``model_construct``). These gates make forgery a deliberate,
greppable act rather than an accident, and the test suite pins them.
"""

from __future__ import annotations

import hashlib
import hmac as _hmac
import secrets
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # avoid a runtime import cycle with artifacts.py
    from swarm.artifacts import ExperimentResult

_IN_RUNNER: ContextVar[bool] = ContextVar("swarm_in_runner", default=False)
_FROM_LEDGER: ContextVar[bool] = ContextVar("swarm_from_ledger", default=False)


class ForgedResultError(ValueError):
    """An ExperimentResult was constructed outside a trusted scope."""


class UnsignedResultError(ValueError):
    """An ExperimentResult's execution proof failed signature verification."""


def in_trusted_scope() -> bool:
    return _IN_RUNNER.get() or _FROM_LEDGER.get()


@contextmanager
def runner_scope():
    """Trusted scope for runners. Only execution/ runner code may enter."""
    token = _IN_RUNNER.set(True)
    try:
        yield
    finally:
        _IN_RUNNER.reset(token)


@contextmanager
def from_ledger_scope():
    """Trusted scope for the ledger re-validating previously accepted artifacts."""
    token = _FROM_LEDGER.set(True)
    try:
        yield
    finally:
        _FROM_LEDGER.reset(token)


def generate_key() -> bytes:
    return secrets.token_bytes(32)


def _result_digest(result: "ExperimentResult") -> bytes:
    """Digest of the result with its signature field blanked."""
    from swarm.hashing import content_hash  # local import: no cycle at module load

    unsigned_proof = result.proof.model_copy(update={"signature": ""})
    unsigned = result.model_copy(update={"proof": unsigned_proof})
    return hashlib.sha256(content_hash(unsigned).encode()).digest()


class Signer:
    """Capability for signing execution proofs.

    Constructed from the ledger's key by wiring code (cli/loop) and handed
    only to runners. Epistemic functions never see it.
    """

    def __init__(self, key: bytes):
        self._key = key

    def sign(self, result: "ExperimentResult") -> str:
        return _hmac.new(self._key, _result_digest(result), "sha256").hexdigest()

    def verify(self, result: "ExperimentResult") -> bool:
        expected = _hmac.new(self._key, _result_digest(result), "sha256").hexdigest()
        return _hmac.compare_digest(expected, result.proof.signature)

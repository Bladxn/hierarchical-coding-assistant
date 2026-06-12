"""The hard rule: results come only from execution."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from conftest import pipeline
from swarm.artifacts import (
    CriterionOutcome,
    ExecutionProof,
    ExperimentResult,
)
from swarm.execution.provenance import (
    Signer,
    UnsignedResultError,
    generate_key,
    runner_scope,
)
from swarm.ledger import Ledger
from swarm.providers.base import ProviderRefusal
from swarm.providers.scripted import ScriptedProvider


def _result_kwargs():
    now = datetime.now(timezone.utc)
    return dict(
        preregistration="pre-x",
        prereg_hash="0" * 64,
        patch="pat-x",
        artifacts="c" * 40,
        outcomes=[CriterionOutcome(criterion_index=0, passed=True)],
        verdict="corroborated",
        proof=ExecutionProof(
            runner="subprocess",
            env_hash="e" * 64,
            started=now,
            finished=now,
        ),
    )


def test_result_cannot_be_constructed_outside_trusted_scope():
    with pytest.raises(ValidationError, match="runner"):
        ExperimentResult(**_result_kwargs())


def test_result_constructs_inside_runner_scope():
    with runner_scope():
        result = ExperimentResult(**_result_kwargs())
    assert result.verdict == "corroborated"


def test_ledger_rejects_unsigned_result(ledger):
    with runner_scope():
        result = ExperimentResult(**_result_kwargs())
    with pytest.raises(UnsignedResultError):
        ledger.append(result)


def test_ledger_rejects_result_signed_with_foreign_key(ledger):
    foreign = Signer(generate_key())
    with runner_scope():
        unsigned = ExperimentResult(**_result_kwargs())
    proof = unsigned.proof.model_copy(update={"signature": foreign.sign(unsigned)})
    forged = unsigned.model_copy(update={"proof": proof})
    with pytest.raises(UnsignedResultError):
        ledger.append(forged)


def test_ledger_accepts_and_round_trips_genuine_result(
    ledger, target_repo, envspec, runner, tmp_path
):
    *_, result = pipeline(ledger, target_repo, envspec, runner)
    rid = ledger.append(result)
    # reload from disk: re-validation happens under from_ledger_scope
    reloaded = Ledger(ledger.path)
    assert reloaded.get(rid).verdict == result.verdict


def test_signature_does_not_survive_tampering(ledger, target_repo, envspec, runner):
    *_, result = pipeline(ledger, target_repo, envspec, runner)
    flipped = result.model_copy(update={"verdict": "falsified"})
    with pytest.raises(UnsignedResultError):
        ledger.append(flipped)


def test_providers_refuse_to_generate_results():
    provider = ScriptedProvider({})
    with pytest.raises(ProviderRefusal):
        provider.parse(system="s", prompt="p", schema=ExperimentResult)

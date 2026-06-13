import inspect

import pytest

from conftest import pipeline
from swarm.artifacts import ExperimentResult, Retraction
from swarm.execution.runner import execute_experiment
from swarm.functions.replicator import replicate, replicate_result


def test_replication_corroborates_and_is_independent(
    ledger, target_repo, envspec, runner
):
    repo, _ = target_repo
    *_, result = pipeline(ledger, target_repo, envspec, runner)
    rid = ledger.append(result)
    artifacts = replicate_result(
        ledger.view(), rid, target_repo=repo, runner=runner, signer=ledger.signer()
    )
    assert len(artifacts) == 1  # no retraction
    replication = artifacts[0]
    assert isinstance(replication, ExperimentResult)
    assert replication.verdict == "corroborated"
    assert replication.replication_of == rid
    assert replication.prereg_hash == result.prereg_hash
    ledger.append(replication)


def test_core_replicate_accepts_only_prereg_and_patch():
    """Independence by construction: the clean-room API cannot receive the
    hypothesis, the observations, or the original outcomes."""
    params = set(inspect.signature(replicate).parameters)
    assert params == {
        "prereg",
        "patch",
        "target_repo",
        "runner",
        "signer",
        "replication_of",
    }


class _ContradictingRunner:
    """Stub runner that 'reproduces' the run but reaches the opposite verdict."""

    name = "subprocess"

    def __init__(self, inner):
        self._inner = inner

    def available(self):
        return True

    def run(self, prereg, patch, workspace, signer, replication_of=None):
        genuine = self._inner.run(prereg, patch, workspace, signer, replication_of)
        flipped = genuine.model_copy(update={"verdict": "falsified"})
        proof = flipped.proof.model_copy(update={"signature": signer.sign(flipped)})
        return flipped.model_copy(update={"proof": proof})


def test_contradicting_replication_triggers_retraction(
    ledger, target_repo, envspec, runner
):
    repo, _ = target_repo
    *_, result = pipeline(ledger, target_repo, envspec, runner)
    rid = ledger.append(result)
    artifacts = replicate_result(
        ledger.view(),
        rid,
        target_repo=repo,
        runner=_ContradictingRunner(runner),
        signer=ledger.signer(),
        reruns=1,
    )
    # two unanimous contradicting replications, then the retraction
    assert len(artifacts) == 3
    assert all(isinstance(a, ExperimentResult) for a in artifacts[:2])
    retraction = artifacts[2]
    assert isinstance(retraction, Retraction)
    assert retraction.retracts == rid
    for artifact in artifacts:
        ledger.append(artifact)
    assert ledger.view().retraction_of(rid) is not None

"""Flake handling (VISION §6): nondeterminism is quarantined, not retracted."""

from conftest import pipeline
from swarm.artifacts import ExperimentResult, MetaphysicsTicket, Retraction
from swarm.canon import evaluate
from swarm.functions.replicator import replicate_result


class _FlakyRunner:
    """Replication verdicts follow a script; the real run still happens so
    results are signed and tree-pinned."""

    name = "subprocess"

    def __init__(self, inner, verdicts):
        self._inner = inner
        self._verdicts = list(verdicts)

    def available(self):
        return True

    def run(self, prereg, patch, workspace, signer, replication_of=None):
        genuine = self._inner.run(prereg, patch, workspace, signer, replication_of)
        verdict = self._verdicts.pop(0)
        if verdict == genuine.verdict:
            return genuine
        flipped = genuine.model_copy(update={"verdict": verdict})
        proof = flipped.proof.model_copy(update={"signature": signer.sign(flipped)})
        return flipped.model_copy(update={"proof": proof})


def test_mixed_verdicts_quarantine_not_retract(ledger, target_repo, envspec, runner):
    repo, _ = target_repo
    *_, result = pipeline(ledger, target_repo, envspec, runner)
    rid = ledger.append(result)  # original: corroborated
    flaky = _FlakyRunner(runner, ["falsified", "corroborated", "falsified"])
    artifacts = replicate_result(
        ledger.view(), rid, target_repo=repo, runner=flaky, signer=ledger.signer(),
        reruns=2,
    )
    replications = [a for a in artifacts if isinstance(a, ExperimentResult)]
    assert len(replications) == 3  # first contradicted, so two more ran
    tickets = [a for a in artifacts if isinstance(a, MetaphysicsTicket)]
    retractions = [a for a in artifacts if isinstance(a, Retraction)]
    assert len(tickets) == 1 and not retractions
    ticket = tickets[0]
    assert ticket.result == rid
    assert ticket.verdicts[0] == "corroborated"  # the original leads the list
    for artifact in artifacts:
        ledger.append(artifact)
    assert ledger.view().metaphysics_for(rid) is not None


def test_unanimous_contradiction_still_retracts(ledger, target_repo, envspec, runner):
    repo, _ = target_repo
    *_, result = pipeline(ledger, target_repo, envspec, runner)
    rid = ledger.append(result)
    flaky = _FlakyRunner(runner, ["falsified", "falsified", "falsified"])
    artifacts = replicate_result(
        ledger.view(), rid, target_repo=repo, runner=flaky, signer=ledger.signer(),
        reruns=2,
    )
    assert any(isinstance(a, Retraction) for a in artifacts)
    assert not any(isinstance(a, MetaphysicsTicket) for a in artifacts)


def test_agreeing_first_replication_runs_no_extras(ledger, target_repo, envspec, runner):
    repo, _ = target_repo
    *_, result = pipeline(ledger, target_repo, envspec, runner)
    rid = ledger.append(result)
    artifacts = replicate_result(
        ledger.view(), rid, target_repo=repo, runner=runner, signer=ledger.signer(),
    )
    assert len(artifacts) == 1  # agreement on the first run: done


def test_quarantined_result_cannot_canonize(ledger, target_repo, envspec, runner):
    repo, _ = target_repo
    *_, result = pipeline(ledger, target_repo, envspec, runner)
    rid = ledger.append(result)
    ticket = MetaphysicsTicket(
        result=rid, verdicts=["corroborated", "falsified"], reason="flaky"
    )
    ledger.append(ticket)
    decision = evaluate(ledger, rid)
    assert not decision.allowed
    assert any("metaphysics" in reason for reason in decision.reasons)

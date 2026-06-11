import pytest

from conftest import CORRECT_PATCH, CRITERIA, WRONG_PATCH, make_patch, pipeline
from swarm.artifacts import (
    CommandCriterion,
    CriterionOutcome,
    Hypothesis,
    Preregistration,
    TestCriterion,
)
from swarm.execution.envspec import EnvSpec
from swarm.execution.runner import TreeMismatchError, decide_verdict
from swarm.execution.workspace import Workspace
from swarm.graph.loop import file_mandate


def test_correct_patch_is_corroborated(ledger, target_repo, envspec, runner):
    *_, result = pipeline(ledger, target_repo, envspec, runner, CORRECT_PATCH)
    assert result.verdict == "corroborated"
    assert all(o.passed for o in result.outcomes)
    assert result.proof.runner == "subprocess"
    assert result.proof.signature


def test_wrong_patch_is_falsified(ledger, target_repo, envspec, runner):
    *_, result = pipeline(ledger, target_repo, envspec, runner, WRONG_PATCH)
    assert result.verdict == "falsified"
    assert not all(o.passed for o in result.outcomes)
    assert not any(o.infra_error for o in result.outcomes)


def _prereg(ledger, target_repo, criteria, envspec):
    repo, base_sha = target_repo
    mid = file_mandate(ledger, "goal", repo)
    hyp_id = ledger.append(Hypothesis(claim="c", mandate=mid))
    prereg = Preregistration(
        hypothesis=hyp_id,
        serves=mid,
        criteria=criteria,
        environment=envspec,
        base_ref=base_sha,
    )
    ledger.append(prereg)
    return prereg


def test_timeout_yields_inconclusive(ledger, target_repo, runner):
    repo, base_sha = target_repo
    slow_env = EnvSpec(timeout_s=1)
    prereg = _prereg(
        ledger,
        target_repo,
        [CommandCriterion(argv=["python", "-c", "import time; time.sleep(10)"])],
        slow_env,
    )
    patch = make_patch(repo, base_sha, prereg.artifact_id, CORRECT_PATCH)
    with Workspace.create(repo, base_sha) as ws:
        result = runner.run(prereg, patch, ws, ledger.signer())
    assert result.verdict == "inconclusive"
    assert result.outcomes[0].infra_error


def test_missing_test_node_is_infra_error_not_failure(ledger, target_repo, envspec, runner):
    repo, base_sha = target_repo
    prereg = _prereg(
        ledger,
        target_repo,
        [TestCriterion(node_id="tests/test_stats.py::test_does_not_exist")],
        envspec,
    )
    patch = make_patch(repo, base_sha, prereg.artifact_id, CORRECT_PATCH)
    with Workspace.create(repo, base_sha) as ws:
        result = runner.run(prereg, patch, ws, ledger.signer())
    assert result.verdict == "inconclusive"


def test_child_env_is_scrubbed_of_pytest_state(ledger, target_repo, envspec, runner):
    repo, base_sha = target_repo
    probe = (
        "import os, sys; "
        "sys.exit(1 if 'PYTEST_CURRENT_TEST' in os.environ else 0)"
    )
    prereg = _prereg(
        ledger,
        target_repo,
        [CommandCriterion(argv=["python", "-c", probe])],
        envspec,
    )
    patch = make_patch(repo, base_sha, prereg.artifact_id, CORRECT_PATCH)
    with Workspace.create(repo, base_sha) as ws:
        result = runner.run(prereg, patch, ws, ledger.signer())
    assert result.verdict == "corroborated", result.outcomes[0].detail


def test_tree_mismatch_is_detected(ledger, target_repo, envspec, runner):
    repo, base_sha = target_repo
    prereg = _prereg(ledger, target_repo, list(CRITERIA), envspec)
    patch = make_patch(repo, base_sha, prereg.artifact_id, CORRECT_PATCH)
    doctored = patch.model_copy(update={"tree_sha": "0" * 40})
    with Workspace.create(repo, base_sha) as ws:
        with pytest.raises(TreeMismatchError):
            runner.run(prereg, doctored, ws, ledger.signer())


def test_runner_records_prereg_hash(ledger, target_repo, envspec, runner):
    from swarm.hashing import content_hash

    _, _, prereg, _, result = pipeline(ledger, target_repo, envspec, runner)
    assert result.prereg_hash == content_hash(prereg)


def test_decide_verdict_rules():
    def outcome(passed, infra=False):
        return CriterionOutcome(criterion_index=0, passed=passed, infra_error=infra)

    assert decide_verdict([outcome(True), outcome(True)]) == "corroborated"
    assert decide_verdict([outcome(True), outcome(False)]) == "falsified"
    assert decide_verdict([outcome(False, infra=True)]) == "inconclusive"
    assert decide_verdict([outcome(True), outcome(False, infra=True)]) == "inconclusive"

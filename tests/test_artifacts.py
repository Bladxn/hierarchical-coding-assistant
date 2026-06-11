import pytest
from pydantic import ValidationError

from swarm.artifacts import (
    ARTIFACT_ADAPTER,
    Evidence,
    Hypothesis,
    Mandate,
    Observation,
    Preregistration,
    TestCriterion,
)
from swarm.execution.envspec import EnvSpec
from swarm.functions.schemas import HypothesisDraft, HypothesisPair


def test_artifacts_are_frozen():
    mandate = Mandate(stated_goal="g", target_repo="/r", base_ref="abc")
    with pytest.raises(ValidationError):
        mandate.stated_goal = "changed"


def test_artifact_id_derives_from_content():
    m1 = Mandate(stated_goal="g", target_repo="/r", base_ref="abc")
    m2 = Mandate(stated_goal="g", target_repo="/r", base_ref="abc")
    m3 = Mandate(stated_goal="other", target_repo="/r", base_ref="abc")
    assert m1.artifact_id == m2.artifact_id
    assert m1.artifact_id != m3.artifact_id
    assert m1.artifact_id.startswith("mnd-")


def test_discriminated_union_round_trip():
    obs = Observation(
        statement="s",
        evidence=[Evidence(command="pytest -q", exit_code=1)],
        observed_at="abc",
        mandate="mnd-x",
    )
    payload = obs.model_dump(mode="json")
    restored = ARTIFACT_ADAPTER.validate_python(payload)
    assert restored == obs


def test_observation_requires_evidence():
    with pytest.raises(ValidationError):
        Observation(statement="s", evidence=[], observed_at="abc", mandate="m")


def test_preregistration_requires_criteria():
    with pytest.raises(ValidationError):
        Preregistration(
            hypothesis="hyp-x",
            serves="mnd-x",
            criteria=[],
            environment=EnvSpec(),
            base_ref="abc",
        )


def test_hypothesis_pair_rejects_a_single_hypothesis():
    with pytest.raises(ValidationError):
        HypothesisPair(hypotheses=[HypothesisDraft(claim="only one", prior=0.5)])


def test_hypothesis_prior_bounds():
    with pytest.raises(ValidationError):
        Hypothesis(claim="c", prior=1.5, mandate="mnd-x")


def test_envspec_hash_pins_environment_identity():
    assert EnvSpec().content_hash() == EnvSpec().content_hash()
    assert EnvSpec().content_hash() != EnvSpec(timeout_s=5).content_hash()
    assert EnvSpec().content_hash() != EnvSpec(env={"X": "1"}).content_hash()


def test_criterion_discriminator():
    prereg = Preregistration(
        hypothesis="hyp-x",
        serves="mnd-x",
        criteria=[TestCriterion(node_id="tests/test_a.py::test_b")],
        environment=EnvSpec(),
        base_ref="abc",
    )
    restored = ARTIFACT_ADAPTER.validate_python(prereg.model_dump(mode="json"))
    assert isinstance(restored.criteria[0], TestCriterion)

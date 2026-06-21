from conftest import CORRECT_PATCH, CRITERIA, WRONG_PATCH, pipeline
from swarm.artifacts import Evidence, FileEdit, Hypothesis, Observation
from swarm.functions.experimentalist import implement, preregister
from swarm.functions.schemas import (
    HypothesisDraft,
    HypothesisPair,
    ObservationDraft,
    PatchDraft,
    PreregDraft,
)
from swarm.functions.scout import scout
from swarm.functions.theorist import theorize
from swarm.providers.scripted import ScriptedProvider


def test_scout_evidence_comes_from_real_commands(ledger, target_repo, envspec, mandate_id):
    repo, base_sha = target_repo
    provider = ScriptedProvider(
        {ObservationDraft: [ObservationDraft(statements=["the mean test fails"])]}
    )
    observations = scout(ledger.view(), provider, repo, envspec)
    assert len(observations) == 1
    obs = observations[0]
    assert obs.observed_at == base_sha
    pytest_evidence = next(e for e in obs.evidence if "pytest" in e.command)
    assert pytest_evidence.exit_code == 1  # the planted bug really fails
    assert "test_mean_of_known_values" in pytest_evidence.output_excerpt
    # and the prompt the provider saw contained the real output
    _, prompt = provider.calls[0]
    assert "test_mean_of_known_values" in prompt


def test_theorist_links_rivals_and_feeds_back_falsifications(
    ledger, target_repo, envspec, mandate_id
):
    provider = ScriptedProvider(
        {
            HypothesisPair: [
                HypothesisPair(
                    hypotheses=[
                        HypothesisDraft(claim="first claim", prior=0.4),
                        HypothesisDraft(claim="second claim", prior=0.6),
                    ]
                )
            ]
        }
    )
    hypotheses = theorize(ledger.view(), provider)
    assert len(hypotheses) == 2
    assert hypotheses[0].rivals == []
    assert hypotheses[1].rivals == [hypotheses[0].artifact_id]


def test_preregister_builds_from_hypothesis(ledger, target_repo, envspec, mandate_id):
    _, base_sha = target_repo
    hyp_id = ledger.append(Hypothesis(claim="c", mandate=mandate_id))
    provider = ScriptedProvider(
        {PreregDraft: [PreregDraft(criteria=CRITERIA, rationale="r")]}
    )
    prereg = preregister(ledger.view(), provider, hyp_id, envspec)
    assert prereg.hypothesis == hyp_id
    assert prereg.serves == mandate_id
    assert prereg.base_ref == base_sha
    assert len(prereg.criteria) == 2


def test_preregister_prompt_includes_observations_and_falsifications(
    ledger, target_repo, envspec, runner
):
    mid, _, _, _, result = pipeline(ledger, target_repo, envspec, runner, WRONG_PATCH)
    ledger.append(result)
    _, base_sha = target_repo
    ledger.append(
        Observation(
            statement="the mean test fails",
            evidence=[
                Evidence(
                    command="pytest tests/test_stats.py::test_mean_of_known_values",
                    output_excerpt="tests/test_stats.py::test_mean_of_known_values failed",
                )
            ],
            observed_at=base_sha,
            mandate=mid,
        )
    )
    hyp_id = ledger.append(Hypothesis(claim="new rival", mandate=mid))
    provider = ScriptedProvider(
        {PreregDraft: [PreregDraft(criteria=CRITERIA, rationale="r")]}
    )

    preregister(ledger.view(), provider, hyp_id, envspec)

    _, prompt = provider.calls[0]
    assert "Relevant observations and evidence" in prompt
    assert "Already-falsified hypotheses" in prompt
    assert "mean() has an off-by-one denominator" in prompt
    assert "test_mean_of_known_values" in prompt
    assert "must map each criterion to the mandate" in prompt


def test_implement_pins_patch_to_prereg_and_tree(ledger, target_repo, envspec, mandate_id):
    from swarm.artifacts import Hypothesis, Preregistration

    repo, base_sha = target_repo
    hyp_id = ledger.append(Hypothesis(claim="c", mandate=mandate_id))
    prereg_id = ledger.append(
        Preregistration(
            hypothesis=hyp_id,
            serves=mandate_id,
            criteria=CRITERIA,
            environment=envspec,
            base_ref=base_sha,
        )
    )
    provider = ScriptedProvider(
        {
            PatchDraft: [
                PatchDraft(
                    edits=[FileEdit(path="buggy_calc/stats.py", new_content=CORRECT_PATCH)]
                )
            ]
        }
    )
    patch = implement(ledger.view(), provider, prereg_id, repo)
    assert patch.preregistration == prereg_id
    assert patch.base_ref == base_sha
    assert len(patch.tree_sha) == 40
    # the implement prompt exposes the immutable criteria and the sources
    _, prompt = provider.calls[0]
    assert "test_mean_of_known_values" in prompt
    assert "buggy_calc/stats.py" in prompt

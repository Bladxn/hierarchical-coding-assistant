"""Preregistration before implementation, structurally."""

import pytest

from conftest import pipeline
from swarm.artifacts import Hypothesis, Preregistration
from swarm.canon import evaluate
from swarm.functions.experimentalist import PreregNotFiledError, implement
from swarm.graph.loop import file_mandate
from swarm.ids import ArtifactId
from swarm.providers.scripted import ScriptedProvider


def test_implement_refuses_unfiled_preregistration(ledger, target_repo):
    repo, _ = target_repo
    file_mandate(ledger, "goal", repo)
    provider = ScriptedProvider({})
    with pytest.raises(PreregNotFiledError):
        implement(ledger.view(), provider, ArtifactId("pre-doesnotexist0000"), repo)


def test_canon_detects_prereg_hash_mismatch(ledger, target_repo, envspec, runner):
    """A result pointing at criteria other than the ones it ran is denied."""
    mid, hyp, prereg, patch, result = pipeline(ledger, target_repo, envspec, runner)
    # File a doctored rival prereg and point a copy of the result at it. The
    # recorded prereg_hash still names the original criteria -> mismatch.
    doctored = Preregistration(
        hypothesis=ledger.append(Hypothesis(claim="other", mandate=mid)),
        serves=mid,
        criteria=prereg.criteria,
        environment=envspec,
        base_ref=prereg.base_ref,
    )
    doctored_id = ledger.append(doctored)
    rid = ledger.append(result)

    redirected = result.model_copy(update={"preregistration": doctored_id})
    # (bypasses signature on purpose: evaluate() must catch it even if a
    # forged envelope ever got in)
    ledger._cache[rid] = redirected  # noqa: SLF001 - simulating a corrupt entry
    decision = evaluate(ledger, rid)
    assert not decision.allowed
    assert any("hash mismatch" in r for r in decision.reasons)

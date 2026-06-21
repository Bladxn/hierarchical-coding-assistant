from conftest import CRITERIA
from swarm.artifacts import Hypothesis, Objection, Preregistration, TestCriterion
from swarm.functions.adversary import attack_prereg
from swarm.functions.schemas import AttackDraft
from swarm.providers.scripted import ScriptedProvider


def _file_prereg(ledger, mandate_id, base_sha, criteria, envspec):
    hyp_id = ledger.append(Hypothesis(claim="c", mandate=mandate_id))
    return ledger.append(
        Preregistration(
            hypothesis=hyp_id,
            serves=mandate_id,
            criteria=criteria,
            environment=envspec,
            base_ref=base_sha,
        )
    )


def test_vacuous_criterion_is_mechanically_blocked(ledger, target_repo, envspec, mandate_id):
    """A criterion that already passes on the unpatched tree proves nothing —
    caught by real execution, no LLM opinion involved."""
    repo, base_sha = target_repo
    prereg_id = _file_prereg(
        ledger,
        mandate_id,
        base_sha,
        [TestCriterion(node_id="tests/test_stats.py::test_total")],  # already green
        envspec,
    )
    provider = ScriptedProvider({AttackDraft: [AttackDraft(objections=[])]})
    attack = attack_prereg(ledger.view(), provider, prereg_id, repo)
    assert attack.verdict == "blocked"
    vacuous = [o for o in attack.objections if o.category == "vacuous"]
    assert vacuous and vacuous[0].blocking


def test_falsifiable_criteria_survive(ledger, target_repo, envspec, mandate_id):
    repo, base_sha = target_repo
    prereg_id = _file_prereg(ledger, mandate_id, base_sha, CRITERIA, envspec)
    provider = ScriptedProvider({AttackDraft: [AttackDraft(objections=[])]})
    attack = attack_prereg(ledger.view(), provider, prereg_id, repo)
    assert attack.verdict == "survived"
    assert attack.target == prereg_id
    _, prompt = provider.calls[0]
    assert "Criterion-to-mandate coverage map" in prompt
    assert "attack whether this is a faithful proxy" in prompt


def test_llm_blocking_objection_blocks(ledger, target_repo, envspec, mandate_id):
    repo, base_sha = target_repo
    prereg_id = _file_prereg(ledger, mandate_id, base_sha, CRITERIA, envspec)
    provider = ScriptedProvider(
        {
            AttackDraft: [
                AttackDraft(
                    objections=[
                        Objection(
                            category="untraceable",
                            description="criteria do not serve the mandate",
                            blocking=True,
                        )
                    ]
                )
            ]
        }
    )
    attack = attack_prereg(ledger.view(), provider, prereg_id, repo)
    assert attack.verdict == "blocked"

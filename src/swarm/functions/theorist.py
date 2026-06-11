"""Theorist: what explains the observations?

Produces competing hypotheses — minimum two, enforced by the schema.
Prior falsifications are fed back into the prompt so the swarm never
re-explores a dead branch without new information (failure is data).
"""

from __future__ import annotations

from swarm.artifacts import Hypothesis
from swarm.ledger import LedgerView
from swarm.providers.base import LLMProvider
from swarm.functions.schemas import HypothesisPair

_SYSTEM = (
    "You are the Theorist function of a scientific software swarm. Propose "
    "rival falsifiable hypotheses that explain the observations. Each claim "
    "must be specific enough that an experiment could kill it. Never repeat "
    "a hypothesis that has already been falsified."
)


def theorize(view: LedgerView, provider: LLMProvider) -> list[Hypothesis]:
    mandate = view.mandate()
    observations = view.observations()
    falsified = [
        view.get(hid).claim for hid in sorted(view.falsified_hypothesis_ids())
    ]
    obs_text = "\n".join(f"- {o.statement}" for o in observations)
    dead_text = (
        "\n".join(f"- {c}" for c in falsified) if falsified else "(none yet)"
    )
    pair = provider.parse(
        system=_SYSTEM,
        prompt=(
            f"Goal: {mandate.stated_goal}\n\n"
            f"Observations:\n{obs_text}\n\n"
            f"Already-falsified hypotheses (do not repeat):\n{dead_text}\n\n"
            "Propose at least two rival hypotheses."
        ),
        schema=HypothesisPair,
        context=observations,
    )
    hypotheses: list[Hypothesis] = []
    observation_ids = [o.artifact_id for o in observations]
    for draft in pair.hypotheses:
        hypotheses.append(
            Hypothesis(
                claim=draft.claim,
                explains=observation_ids,
                # ids are content-derived, so rivalry links point backwards
                rivals=[h.artifact_id for h in hypotheses],
                prior=draft.prior,
                mandate=mandate.artifact_id,
            )
        )
    return hypotheses

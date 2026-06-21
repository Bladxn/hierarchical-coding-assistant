"""Adversary: how is this claim wrong?

Phase C seed. Attacks the preregistration *before* implementation begins —
the cheapest place to kill bad criteria. Two layers:

1. Mechanical vacuity check (no LLM): every criterion is executed against
   the *unmodified* base tree. A criterion that already passes cannot be
   failed by the status quo — "a test that cannot fail proves nothing" —
   and is a blocking objection.
2. LLM critique: criteria that could be gamed, or that don't trace to the
   mandate.
"""

from __future__ import annotations

from pathlib import Path

from swarm.artifacts import Attack, Objection, Preregistration
from swarm.execution import project_adapter
from swarm.execution.workspace import Workspace
from swarm.ids import ArtifactId
from swarm.ledger import LedgerView
from swarm.providers.base import LLMProvider
from swarm.functions.schemas import AttackDraft

_SYSTEM = (
    "You are the Adversary function of a scientific software swarm, attacking "
    "a preregistration before any code is written. Your question: what could "
    "pass these criteria while still violating the stated goal? Flag criteria "
    "that are gameable, untraceable to the mandate, or underspecified. Raise "
    "`blocking=true` only for objections that make the experiment worthless."
)


def attack_prereg(
    view: LedgerView,
    provider: LLMProvider,
    prereg_id: ArtifactId,
    target_repo: Path | str,
) -> Attack:
    prereg: Preregistration = view.get(prereg_id)
    mandate = view.mandate()
    objections: list[Objection] = []

    # Layer 1: mechanical vacuity check against the unpatched tree.
    with Workspace.create(target_repo, prereg.base_ref) as ws:
        for i, criterion in enumerate(prereg.criteria):
            outcome, _ = project_adapter.evaluate_criterion(
                i, criterion, ws, prereg.environment
            )
            if outcome.passed:
                objections.append(
                    Objection(
                        category="vacuous",
                        description=(
                            f"criterion {i} already passes on the unmodified base "
                            f"tree ({outcome.detail}); it cannot falsify anything"
                        ),
                        blocking=True,
                    )
                )

    # Layer 2: LLM critique of the criteria against the mandate.
    criteria_text = "\n".join(
        f"{i}: {c.model_dump_json()}" for i, c in enumerate(prereg.criteria)
    )
    coverage_text = "\n".join(
        f"{i}: criterion {i} is intended to serve mandate {prereg.serves}; "
        "attack whether this is a faithful proxy for the user's goal."
        for i, _ in enumerate(prereg.criteria)
    )
    draft = provider.parse(
        system=_SYSTEM,
        prompt=(
            f"Mandate: {mandate.stated_goal}\n\n"
            f"Preregistered criteria:\n{criteria_text}\n\n"
            f"Criterion-to-mandate coverage map:\n{coverage_text}\n\n"
            "Attack the criteria and their mandate coverage."
        ),
        schema=AttackDraft,
        context=[prereg],
    )
    objections.extend(draft.objections)

    verdict = "blocked" if any(o.blocking for o in objections) else "survived"
    return Attack(target=prereg_id, objections=objections, verdict=verdict)

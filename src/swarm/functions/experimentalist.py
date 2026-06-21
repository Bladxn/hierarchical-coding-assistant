"""Experimentalist: preregister, then — and only then — implement.

`implement()` loads criteria exclusively from the ledger and refuses to
run if the preregistration is not filed, so "define done before writing
the first line" is a structural property, not a convention.
"""

from __future__ import annotations

from pathlib import Path

from swarm.artifacts import PatchArtifact, Preregistration
from swarm.execution.envspec import EnvSpec
from swarm.execution import project_adapter
from swarm.execution.workspace import Workspace
from swarm.ids import ArtifactId
from swarm.ledger import LedgerView
from swarm.providers.base import LLMProvider
from swarm.functions.schemas import PatchDraft, PreregDraft
from swarm.textutil import head_tail

_PREREG_SYSTEM = (
    "You are the Experimentalist function of a scientific software swarm, "
    "designing a preregistration. Choose the cheapest criteria that can "
    "falsify the hypothesis: concrete pytest node ids that must pass, and "
    "commands whose exit codes must match. Criteria are committed before "
    "any implementation exists and cannot be changed afterwards. In the "
    "rationale, map each criterion to the mandate and explain what it can "
    "falsify."
)

_IMPLEMENT_SYSTEM = (
    "You are the Experimentalist function of a scientific software swarm, "
    "implementing a preregistered experiment. Produce whole-file edits that "
    "make the preregistered criteria pass IF the hypothesis is true. Change "
    "only what the hypothesis warrants."
)

class PreregNotFiledError(RuntimeError):
    """Implementation attempted before the preregistration was in the ledger."""


def preregister(
    view: LedgerView,
    provider: LLMProvider,
    hypothesis_id: ArtifactId,
    env: EnvSpec,
) -> Preregistration:
    mandate = view.mandate()
    hypothesis = view.get(hypothesis_id)
    prior_objections = [
        f"- [{o.category}] {o.description}"
        for attack in view.blocked_attacks()
        for o in attack.objections
        if o.blocking
    ]
    objections_text = (
        "Earlier preregistrations were blocked for these reasons; do not repeat them:\n"
        + "\n".join(prior_objections)
        if prior_objections
        else ""
    )
    observations_text = _observations_with_evidence(view)
    falsified_text = _falsified_hypotheses(view)
    draft = provider.parse(
        system=_PREREG_SYSTEM,
        prompt=(
            f"Goal (mandate): {mandate.stated_goal}\n"
            f"Hypothesis under test: {hypothesis.claim}\n\n"
            f"Relevant observations and evidence:\n{observations_text}\n\n"
            f"Already-falsified hypotheses:\n{falsified_text}\n\n"
            f"{objections_text}\n"
            "Define the success criteria for this experiment. The rationale "
            "must map each criterion to the mandate and state what evidence "
            "would falsify the hypothesis."
        ),
        schema=PreregDraft,
        context=[hypothesis, *view.observations()],
    )
    return Preregistration(
        hypothesis=hypothesis_id,
        serves=mandate.artifact_id,
        criteria=draft.criteria,
        environment=env,
        base_ref=mandate.base_ref,
    )


def _observations_with_evidence(view: LedgerView) -> str:
    chunks: list[str] = []
    for obs in view.observations():
        evidence_lines = []
        for evidence in obs.evidence[:3]:
            excerpt = head_tail(evidence.output_excerpt, 500, 500)
            evidence_lines.append(
                f"  $ {evidence.command} (exit {evidence.exit_code})\n{excerpt}"
            )
        chunks.append(f"- {obs.statement}\n" + "\n".join(evidence_lines))
    return "\n\n".join(chunks) if chunks else "(none recorded)"


def _falsified_hypotheses(view: LedgerView) -> str:
    falsified = [
        view.get(hid).claim for hid in sorted(view.falsified_hypothesis_ids())
    ]
    return "\n".join(f"- {claim}" for claim in falsified) if falsified else "(none yet)"


def _implementation_evidence(view: LedgerView) -> list:
    evidence = []
    for obs in view.observations():
        evidence.extend(obs.evidence)
    return evidence


def implement(
    view: LedgerView,
    provider: LLMProvider,
    prereg_id: ArtifactId,
    target_repo: Path | str,
) -> PatchArtifact:
    if prereg_id not in view:
        raise PreregNotFiledError(
            f"preregistration {prereg_id} is not in the ledger; "
            "criteria must be committed before implementation begins"
        )
    prereg: Preregistration = view.get(prereg_id)
    hypothesis = view.get(prereg.hypothesis)
    criteria_text = "\n".join(f"- {c.model_dump_json()}" for c in prereg.criteria)
    with Workspace.create(target_repo, prereg.base_ref) as ws:
        source_context = project_adapter.implementation_context(
            ws, _implementation_evidence(view)
        )
        draft = provider.parse(
            system=_IMPLEMENT_SYSTEM,
            prompt=(
                f"Hypothesis: {hypothesis.claim}\n\n"
                f"Preregistered criteria (immutable):\n{criteria_text}\n\n"
                f"Targeted source context:\n{source_context}\n\n"
                "Produce the edits."
            ),
            schema=PatchDraft,
            context=[prereg],
        )
        commit_sha, tree_sha = ws.apply_edits(draft.edits)
    return PatchArtifact(
        preregistration=prereg_id,
        edits=draft.edits,
        base_ref=prereg.base_ref,
        commit_sha=commit_sha,
        tree_sha=tree_sha,
    )

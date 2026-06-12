"""Experimentalist: preregister, then — and only then — implement.

`implement()` loads criteria exclusively from the ledger and refuses to
run if the preregistration is not filed, so "define done before writing
the first line" is a structural property, not a convention.
"""

from __future__ import annotations

from pathlib import Path

from swarm.artifacts import PatchArtifact, Preregistration
from swarm.execution.envspec import EnvSpec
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
    "any implementation exists and cannot be changed afterwards."
)

_IMPLEMENT_SYSTEM = (
    "You are the Experimentalist function of a scientific software swarm, "
    "implementing a preregistered experiment. Produce whole-file edits that "
    "make the preregistered criteria pass IF the hypothesis is true. Change "
    "only what the hypothesis warrants."
)

_MAX_FILE_CHARS = 8000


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
    draft = provider.parse(
        system=_PREREG_SYSTEM,
        prompt=(
            f"Goal (mandate): {mandate.stated_goal}\n"
            f"Hypothesis under test: {hypothesis.claim}\n\n"
            f"{objections_text}\n"
            "Define the success criteria for this experiment."
        ),
        schema=PreregDraft,
        context=[hypothesis],
    )
    return Preregistration(
        hypothesis=hypothesis_id,
        serves=mandate.artifact_id,
        criteria=draft.criteria,
        environment=env,
        base_ref=mandate.base_ref,
    )


def _workspace_sources(workspace: Workspace) -> str:
    chunks = []
    for path in sorted(workspace.path.rglob("*.py")):
        if ".git" in path.parts:
            continue
        rel = path.relative_to(workspace.path)
        text = head_tail(path.read_text(), _MAX_FILE_CHARS - 2000, 2000)
        chunks.append(f"--- {rel} ---\n{text}")
    return "\n\n".join(chunks)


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
        draft = provider.parse(
            system=_IMPLEMENT_SYSTEM,
            prompt=(
                f"Hypothesis: {hypothesis.claim}\n\n"
                f"Preregistered criteria (immutable):\n{criteria_text}\n\n"
                f"Source files:\n{_workspace_sources(ws)}\n\n"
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

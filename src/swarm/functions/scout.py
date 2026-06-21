"""Scout: what is true of this system right now?

Evidence is gathered mechanically — real commands, real output. The
provider is asked only to summarize the evidence into statements; it never
manufactures evidence. (Obligation: report observations with provenance,
never interpret.)
"""

from __future__ import annotations

from pathlib import Path

from swarm.artifacts import Evidence, Observation
from swarm.execution.envspec import EnvSpec
from swarm.execution import project_adapter
from swarm.execution.workspace import Workspace
from swarm.ledger import LedgerView
from swarm.providers.base import LLMProvider
from swarm.functions.schemas import ObservationDraft

_SYSTEM = (
    "You are the Scout function of a scientific software swarm. You receive "
    "raw evidence captured from real command runs against the codebase. "
    "Summarize it into precise, factual statements. Never speculate about "
    "causes; never propose fixes. State only what the evidence shows."
)


def gather_evidence(workspace: Workspace, env: EnvSpec) -> list[Evidence]:
    return project_adapter.gather_baseline_evidence(workspace, env)


def scout(
    view: LedgerView,
    provider: LLMProvider,
    target_repo: Path | str,
    env: EnvSpec,
) -> list[Observation]:
    mandate = view.mandate()
    with Workspace.create(target_repo, mandate.base_ref) as ws:
        evidence = gather_evidence(ws, env)
    evidence_text = "\n\n".join(
        f"$ {e.command}\n(exit {e.exit_code})\n{e.output_excerpt}" for e in evidence
    )
    draft = provider.parse(
        system=_SYSTEM,
        prompt=(
            f"Goal under investigation: {mandate.stated_goal}\n\n"
            f"Evidence captured at {mandate.base_ref}:\n{evidence_text}\n\n"
            "Summarize the evidence into factual statements."
        ),
        schema=ObservationDraft,
    )
    return [
        Observation(
            statement=statement,
            evidence=evidence,
            observed_at=mandate.base_ref,
            mandate=mandate.artifact_id,
        )
        for statement in draft.statements
    ]

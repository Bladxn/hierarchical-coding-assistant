"""Replicator: does it survive in a clean room?

Independence by construction: the core function accepts only the
preregistration and the patch — never the hypothesis, the observations, or
the original result's outcomes — so it cannot inherit the original run's
blind spots. A fresh clone is created, the patch is re-applied (the runner
asserts the pinned tree sha is reproduced), and the criteria are re-run.

A replication that contradicts the original verdict triggers an automatic
Retraction.
"""

from __future__ import annotations

from pathlib import Path

from swarm.artifacts import (
    Artifact,
    ExperimentResult,
    PatchArtifact,
    Preregistration,
    Retraction,
)
from swarm.execution.provenance import Signer
from swarm.execution.runner import Runner
from swarm.execution.workspace import Workspace
from swarm.ids import ArtifactId
from swarm.ledger import LedgerView


def replicate(
    prereg: Preregistration,
    patch: PatchArtifact,
    *,
    target_repo: Path | str,
    runner: Runner,
    signer: Signer,
    replication_of: ArtifactId,
) -> ExperimentResult:
    """Clean-room re-run from the preregistration and patch alone."""
    with Workspace.create(target_repo, prereg.base_ref) as ws:
        return runner.run(prereg, patch, ws, signer, replication_of=replication_of)


def replicate_result(
    view: LedgerView,
    result_id: ArtifactId,
    *,
    target_repo: Path | str,
    runner: Runner,
    signer: Signer,
) -> list[Artifact]:
    """Resolve a result's prereg+patch, replicate, retract on contradiction.

    Returns the artifacts to append: the replication, plus a Retraction if
    the verdicts disagree.
    """
    original: ExperimentResult = view.get(result_id)
    prereg = view.get(original.preregistration)
    patch = view.get(original.patch)
    replication = replicate(
        prereg,
        patch,
        target_repo=target_repo,
        runner=runner,
        signer=signer,
        replication_of=result_id,
    )
    artifacts: list[Artifact] = [replication]
    if replication.verdict != original.verdict:
        artifacts.append(
            Retraction(
                retracts=result_id,
                reason=(
                    f"replication verdict {replication.verdict!r} contradicts "
                    f"original {original.verdict!r}"
                ),
            )
        )
    return artifacts

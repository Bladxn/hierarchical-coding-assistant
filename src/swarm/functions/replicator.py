"""Replicator: does it survive in a clean room?

Independence by construction: the core function accepts only the
preregistration and the patch — never the hypothesis, the observations, or
the original result's outcomes — so it cannot inherit the original run's
blind spots. A fresh clone is created, the patch is re-applied (the runner
asserts the pinned tree sha is reproduced), and the criteria are re-run.

A first replication that contradicts the original verdict is not taken at
face value: further independent replications run to separate determinism
from flakiness (VISION §6). Unanimous contradiction -> Retraction.
Mixed verdicts -> a MetaphysicsTicket quarantines the result for study;
nondeterminism is a research subject, not grounds for retraction.
"""

from __future__ import annotations

from pathlib import Path

from swarm.artifacts import (
    Artifact,
    ExperimentResult,
    MetaphysicsTicket,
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
    reruns: int = 2,
) -> list[Artifact]:
    """Resolve a result's prereg+patch, replicate, and adjudicate.

    Returns the artifacts to append: every replication run, plus either a
    Retraction (replications unanimously contradict the original) or a
    MetaphysicsTicket (replications disagree among themselves). A single
    agreeing replication ends the matter, as before.
    """
    original: ExperimentResult = view.get(result_id)
    prereg = view.get(original.preregistration)
    patch = view.get(original.patch)

    def run_once() -> ExperimentResult:
        return replicate(
            prereg,
            patch,
            target_repo=target_repo,
            runner=runner,
            signer=signer,
            replication_of=result_id,
        )

    replications = [run_once()]
    if replications[0].verdict != original.verdict:
        # contradiction: gather evidence before judging
        for _ in range(reruns):
            replications.append(run_once())

    artifacts: list[Artifact] = list(replications)
    verdicts = [r.verdict for r in replications]
    if verdicts[0] == original.verdict:
        return artifacts
    if all(v == verdicts[0] for v in verdicts):
        artifacts.append(
            Retraction(
                retracts=result_id,
                reason=(
                    f"{len(verdicts)} independent replication(s) returned "
                    f"{verdicts[0]!r}, contradicting original {original.verdict!r}"
                ),
            )
        )
    else:
        artifacts.append(
            MetaphysicsTicket(
                result=result_id,
                verdicts=[original.verdict, *verdicts],
                reason=(
                    "replication verdicts disagree across "
                    f"{len(verdicts)} clean-room runs: nondeterministic result "
                    "quarantined for study"
                ),
            )
        )
    return artifacts

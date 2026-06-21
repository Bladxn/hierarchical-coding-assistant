"""Runner protocol and the shared criterion-evaluation machinery.

Verdict semantics (VISION.md §6): all criteria pass -> corroborated; any
clean failure -> falsified; any infrastructure error (timeout, crashed
collection, missing tests) -> inconclusive. Nondeterminism is a research
subject, not a retry loop.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Protocol

from swarm.artifacts import (
    Criterion,
    CriterionOutcome,
    Evidence,
    ExecutionProof,
    ExperimentResult,
    PatchArtifact,
    Preregistration,
    Verdict,
)
from swarm.execution.envspec import EnvSpec
from swarm.execution import project_adapter
from swarm.execution.provenance import Signer, runner_scope
from swarm.execution.workspace import Workspace
from swarm.hashing import content_hash, sha256_text
from swarm.ids import ArtifactId


Evaluator = Callable[
    [int, "Criterion", "Workspace", "EnvSpec"],
    tuple["CriterionOutcome", "Evidence"],
]


class RunnerUnavailable(RuntimeError):
    pass


class TreeMismatchError(RuntimeError):
    """Applying the patch did not reproduce the pinned tree sha."""


class Runner(Protocol):
    name: str

    def available(self) -> bool: ...

    def run(
        self,
        prereg: Preregistration,
        patch: PatchArtifact,
        workspace: Workspace,
        signer: Signer,
        replication_of: ArtifactId | None = None,
    ) -> ExperimentResult: ...


def evaluate_criterion(
    index: int, criterion: Criterion, workspace: Workspace, env: EnvSpec
) -> tuple[CriterionOutcome, Evidence]:
    return project_adapter.evaluate_criterion(index, criterion, workspace, env)


def decide_verdict(outcomes: list[CriterionOutcome]) -> Verdict:
    if any(o.infra_error for o in outcomes):
        return "inconclusive"
    if all(o.passed for o in outcomes):
        return "corroborated"
    return "falsified"


def execute_experiment(
    runner_name: str,
    prereg: Preregistration,
    patch: PatchArtifact,
    workspace: Workspace,
    signer: Signer,
    replication_of: ArtifactId | None = None,
    evaluator: "Evaluator | None" = None,
) -> ExperimentResult:
    """Shared run path for all runners.

    Applies the patch to a base-ref workspace, asserts the pinned tree sha
    is reproduced, evaluates every criterion (via the runner-specific
    evaluator), and emits a signed result.
    """
    evaluate = evaluator or evaluate_criterion
    if patch.preregistration != prereg.artifact_id:
        raise ValueError("patch does not reference this preregistration")
    prereg_hash = content_hash(prereg)
    started = datetime.now(timezone.utc)

    commit_sha, tree_sha = workspace.apply_edits(list(patch.edits))
    if tree_sha != patch.tree_sha:
        raise TreeMismatchError(
            f"patch tree {patch.tree_sha[:12]} not reproduced (got {tree_sha[:12]})"
        )

    outcomes: list[CriterionOutcome] = []
    evidences: list[Evidence] = []
    for i, criterion in enumerate(prereg.criteria):
        outcome, evidence = evaluate(i, criterion, workspace, prereg.environment)
        outcomes.append(outcome)
        evidences.append(evidence)

    finished = datetime.now(timezone.utc)
    stdout_digest = sha256_text("\n".join(e.output_excerpt for e in evidences))
    last = evidences[-1]
    with runner_scope():
        unsigned = ExperimentResult(
            preregistration=prereg.artifact_id,
            prereg_hash=prereg_hash,
            patch=patch.artifact_id,
            artifacts=commit_sha,
            outcomes=outcomes,
            verdict=decide_verdict(outcomes),
            proof=ExecutionProof(
                runner=runner_name,
                env_hash=prereg.environment.content_hash(),
                started=started,
                finished=finished,
                argv=last.command.split(" "),
                exit_code=last.exit_code,
                stdout_sha256=stdout_digest,
                signature="",
            ),
            replication_of=replication_of,
        )
    signature = signer.sign(unsigned)
    signed_proof = unsigned.proof.model_copy(update={"signature": signature})
    return unsigned.model_copy(update={"proof": signed_proof})

"""Runner protocol and the shared criterion-evaluation machinery.

Verdict semantics (VISION.md §6): all criteria pass -> corroborated; any
clean failure -> falsified; any infrastructure error (timeout, crashed
collection, missing tests) -> inconclusive. Nondeterminism is a research
subject, not a retry loop.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Protocol

from swarm.artifacts import (
    CommandCriterion,
    Criterion,
    CriterionOutcome,
    Evidence,
    ExecutionProof,
    ExperimentResult,
    PatchArtifact,
    Preregistration,
    TestCriterion,
    Verdict,
)
from swarm.execution.envspec import EnvSpec
from swarm.execution.provenance import Signer, runner_scope
from swarm.execution.workspace import Workspace
from swarm.hashing import content_hash, sha256_text
from swarm.ids import ArtifactId
from swarm.textutil import head_tail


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


def scrubbed_env(env: EnvSpec, workspace: Workspace) -> dict[str, str]:
    """Allowlist environment for child processes.

    Strips pytest/coverage state inherited from the orchestrating process
    (the suite itself runs under pytest) and pins PYTHONPATH to the
    workspace so the target package resolves there and nowhere else.
    """
    allow = ("PATH", "HOME", "LANG", "TMPDIR")
    child = {k: os.environ[k] for k in allow if k in os.environ}
    child["PYTHONDONTWRITEBYTECODE"] = "1"
    child["PYTHONPATH"] = str(workspace.path)
    child.update(env.env)
    return child


def parse_junit(xml_path: Path) -> tuple[int, int, int]:
    """Return (tests, failures, errors) summed over all testsuites."""
    root = ET.parse(xml_path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root)
    tests = sum(int(s.get("tests", 0)) for s in suites)
    failures = sum(int(s.get("failures", 0)) for s in suites)
    errors = sum(int(s.get("errors", 0)) for s in suites)
    return tests, failures, errors


def evaluate_criterion(
    index: int, criterion: Criterion, workspace: Workspace, env: EnvSpec
) -> tuple[CriterionOutcome, Evidence]:
    if isinstance(criterion, TestCriterion):
        return _evaluate_test(index, criterion, workspace, env)
    if isinstance(criterion, CommandCriterion):
        return _evaluate_command(index, criterion, workspace, env)
    raise TypeError(f"unknown criterion: {criterion!r}")


def _run(
    argv: list[str], workspace: Workspace, env: EnvSpec
) -> tuple[subprocess.CompletedProcess | None, str]:
    try:
        proc = subprocess.run(
            argv,
            cwd=workspace.path,
            env=scrubbed_env(env, workspace),
            capture_output=True,
            text=True,
            timeout=env.timeout_s,
        )
        return proc, ""
    except subprocess.TimeoutExpired:
        return None, f"timed out after {env.timeout_s}s"


def _evaluate_test(
    index: int, criterion: TestCriterion, workspace: Workspace, env: EnvSpec
) -> tuple[CriterionOutcome, Evidence]:
    with tempfile.TemporaryDirectory() as tmp:
        junit = Path(tmp) / "junit.xml"
        argv = [
            sys.executable,
            "-m",
            "pytest",
            criterion.node_id,
            "-q",
            "-p",
            "no:cacheprovider",
            f"--junit-xml={junit}",
            "--rootdir",
            str(workspace.path),
        ]
        proc, timeout_detail = _run(argv, workspace, env)
        if proc is None:
            outcome = CriterionOutcome(
                criterion_index=index, passed=False, detail=timeout_detail, infra_error=True
            )
            evidence = Evidence(command=" ".join(argv), cwd=str(workspace.path),
                                output_excerpt=timeout_detail)
            return outcome, evidence

        excerpt = head_tail(proc.stdout + proc.stderr, 1000, 1000)
        evidence = Evidence(
            command=" ".join(argv),
            cwd=str(workspace.path),
            exit_code=proc.returncode,
            output_excerpt=excerpt,
        )
        # pytest exit codes: 0 ok, 1 test failures, >=2 infra (interrupted,
        # internal error, usage error, no tests collected)
        if proc.returncode not in (0, 1) or not junit.exists():
            return (
                CriterionOutcome(
                    criterion_index=index,
                    passed=False,
                    detail=f"pytest exited {proc.returncode} (infrastructure error)",
                    infra_error=True,
                ),
                evidence,
            )
        tests, failures, errors = parse_junit(junit)
        if tests == 0:
            return (
                CriterionOutcome(
                    criterion_index=index,
                    passed=False,
                    detail=f"no tests collected for {criterion.node_id}",
                    infra_error=True,
                ),
                evidence,
            )
        passed = proc.returncode == 0 and failures == 0 and errors == 0
        detail = f"{criterion.node_id}: {tests} test(s), {failures} failure(s), {errors} error(s)"
        return CriterionOutcome(criterion_index=index, passed=passed, detail=detail), evidence


def _evaluate_command(
    index: int, criterion: CommandCriterion, workspace: Workspace, env: EnvSpec
) -> tuple[CriterionOutcome, Evidence]:
    argv = list(criterion.argv)
    if argv[0] == "python":
        argv[0] = sys.executable
    proc, timeout_detail = _run(argv, workspace, env)
    if proc is None:
        return (
            CriterionOutcome(
                criterion_index=index, passed=False, detail=timeout_detail, infra_error=True
            ),
            Evidence(command=" ".join(argv), cwd=str(workspace.path),
                     output_excerpt=timeout_detail),
        )
    evidence = Evidence(
        command=" ".join(argv),
        cwd=str(workspace.path),
        exit_code=proc.returncode,
        output_excerpt=head_tail(proc.stdout + proc.stderr, 1000, 1000),
    )
    passed = proc.returncode == criterion.expect_exit
    detail = f"exit {proc.returncode} (expected {criterion.expect_exit})"
    return CriterionOutcome(criterion_index=index, passed=passed, detail=detail), evidence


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

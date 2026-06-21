"""DockerRunner: criteria evaluated inside a network-less container.

The hermetic path. Images are derived from the EnvSpec and tagged by its
content hash, so identical specs share a cached image (VISION.md §6).
Feature-detected: in environments without a Docker daemon, ``available()``
is False and callers fall back to SubprocessRunner.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from swarm.artifacts import (
    CommandCriterion,
    Criterion,
    CriterionOutcome,
    Evidence,
    ExperimentResult,
    PatchArtifact,
    Preregistration,
    TestCriterion,
)
from swarm.execution.envspec import EnvSpec
from swarm.execution import project_adapter
from swarm.execution.provenance import Signer
from swarm.execution.runner import RunnerUnavailable, execute_experiment
from swarm.execution.workspace import Workspace
from swarm.ids import ArtifactId
from swarm.textutil import head_tail

_DOCKERFILE = """\
FROM {base}
RUN pip install --no-cache-dir pytest
WORKDIR /work
"""


class DockerRunner:
    name = "docker"

    def image_tag(self, env: EnvSpec) -> str:
        return f"swarm-env:{env.content_hash()[:16]}"

    def base_image(self, env: EnvSpec) -> str:
        return env.image or f"python:{env.python}-slim"

    def available(self) -> bool:
        if shutil.which("docker") is None:
            return False
        try:
            proc = subprocess.run(
                ["docker", "info"], capture_output=True, timeout=10
            )
            return proc.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    def ensure_image(self, env: EnvSpec) -> str:
        tag = self.image_tag(env)
        if subprocess.run(
            ["docker", "image", "inspect", tag], capture_output=True
        ).returncode == 0:
            return tag  # cached by EnvSpec content hash
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Dockerfile").write_text(
                _DOCKERFILE.format(base=self.base_image(env))
            )
            proc = subprocess.run(
                ["docker", "build", "-q", "-t", tag, tmp],
                capture_output=True,
                text=True,
                timeout=600,
            )
            if proc.returncode != 0:
                raise RunnerUnavailable(f"image build failed: {proc.stderr[-500:]}")
        return tag

    def _container_argv(
        self, env: EnvSpec, workspace: Workspace, inner: list[str]
    ) -> list[str]:
        env_flags: list[str] = []
        for k, v in sorted(env.env.items()):
            env_flags += ["-e", f"{k}={v}"]
        return [
            "docker",
            "run",
            "--rm",
            "--network=none",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
            "-e",
            "PYTHONPATH=/work",
            *env_flags,
            "-v",
            f"{workspace.path}:/work",
            "-w",
            "/work",
            self.image_tag(env),
            *inner,
        ]

    def _evaluate(
        self, index: int, criterion: Criterion, workspace: Workspace, env: EnvSpec
    ) -> tuple[CriterionOutcome, Evidence]:
        junit_rel = ".swarm-junit.xml"
        junit_host = workspace.path / junit_rel
        if isinstance(criterion, TestCriterion):
            inner = [
                "python",
                "-m",
                "pytest",
                criterion.node_id,
                "-q",
                "-p",
                "no:cacheprovider",
                f"--junit-xml=/work/{junit_rel}",
                "--rootdir",
                "/work",
            ]
        elif isinstance(criterion, CommandCriterion):
            inner = list(criterion.argv)
        else:  # pragma: no cover - exhaustive over Criterion
            raise TypeError(f"unknown criterion: {criterion!r}")

        argv = self._container_argv(env, workspace, inner)
        try:
            proc = subprocess.run(
                argv, capture_output=True, text=True, timeout=env.timeout_s
            )
        except subprocess.TimeoutExpired:
            detail = f"timed out after {env.timeout_s}s"
            return (
                CriterionOutcome(
                    criterion_index=index, passed=False, detail=detail, infra_error=True
                ),
                Evidence(command=" ".join(argv), output_excerpt=detail),
            )
        evidence = Evidence(
            command=" ".join(argv),
            exit_code=proc.returncode,
            output_excerpt=head_tail(proc.stdout + proc.stderr, 1000, 1000),
        )
        if isinstance(criterion, CommandCriterion):
            passed = proc.returncode == criterion.expect_exit
            detail = f"exit {proc.returncode} (expected {criterion.expect_exit})"
            return (
                CriterionOutcome(criterion_index=index, passed=passed, detail=detail),
                evidence,
            )
        try:
            if proc.returncode not in (0, 1) or not junit_host.exists():
                return (
                    CriterionOutcome(
                        criterion_index=index,
                        passed=False,
                        detail=f"pytest exited {proc.returncode} (infrastructure error)",
                        infra_error=True,
                    ),
                    evidence,
                )
            tests, failures, errors = project_adapter.parse_junit(junit_host)
        finally:
            junit_host.unlink(missing_ok=True)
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

    def run(
        self,
        prereg: Preregistration,
        patch: PatchArtifact,
        workspace: Workspace,
        signer: Signer,
        replication_of: ArtifactId | None = None,
    ) -> ExperimentResult:
        if not self.available():
            raise RunnerUnavailable("no Docker daemon")
        self.ensure_image(prereg.environment)
        return execute_experiment(
            self.name,
            prereg,
            patch,
            workspace,
            signer,
            replication_of,
            evaluator=self._evaluate,
        )

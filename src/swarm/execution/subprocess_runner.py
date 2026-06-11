"""SubprocessRunner: pytest in a scrubbed subprocess against a fresh clone.

Hermetic-ish: fresh workspace per run, allowlisted environment, pinned
rootdir/cwd, no cache plugin, hard timeout mapped to "inconclusive". The
fully hermetic path is DockerRunner when a daemon is available.
"""

from __future__ import annotations

from swarm.artifacts import ExperimentResult, PatchArtifact, Preregistration
from swarm.execution.provenance import Signer
from swarm.execution.runner import execute_experiment
from swarm.execution.workspace import Workspace
from swarm.ids import ArtifactId


class SubprocessRunner:
    name = "subprocess"

    def available(self) -> bool:
        return True

    def run(
        self,
        prereg: Preregistration,
        patch: PatchArtifact,
        workspace: Workspace,
        signer: Signer,
        replication_of: ArtifactId | None = None,
    ) -> ExperimentResult:
        return execute_experiment(
            self.name, prereg, patch, workspace, signer, replication_of
        )

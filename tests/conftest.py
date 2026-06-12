from pathlib import Path

import pytest

from swarm.artifacts import FileEdit, Hypothesis, PatchArtifact, Preregistration
from swarm.demo import _CORRECT_PATCH, _CRITERIA, _WRONG_PATCH, materialize_target
from swarm.execution.envspec import EnvSpec
from swarm.execution.subprocess_runner import SubprocessRunner
from swarm.execution.workspace import Workspace
from swarm.graph.loop import file_mandate
from swarm.ledger import Ledger

CORRECT_PATCH = _CORRECT_PATCH
WRONG_PATCH = _WRONG_PATCH
CRITERIA = _CRITERIA


@pytest.fixture
def target_repo(tmp_path) -> tuple[Path, str]:
    """A materialized buggy_calc git repo: (path, base_sha)."""
    return materialize_target(tmp_path)


@pytest.fixture
def ledger(tmp_path) -> Ledger:
    return Ledger(tmp_path / "ledger")


@pytest.fixture
def envspec() -> EnvSpec:
    return EnvSpec(timeout_s=60)


@pytest.fixture
def runner() -> SubprocessRunner:
    return SubprocessRunner()


@pytest.fixture
def mandate_id(ledger, target_repo) -> str:
    repo, _ = target_repo
    return file_mandate(ledger, "fix the failing test in buggy_calc", repo)


def make_patch(
    target: Path, base_ref: str, prereg_id: str, content: str
) -> PatchArtifact:
    """Build a PatchArtifact by actually applying edits in a workspace."""
    edits = [FileEdit(path="buggy_calc/stats.py", new_content=content)]
    with Workspace.create(target, base_ref) as ws:
        commit_sha, tree_sha = ws.apply_edits(edits)
    return PatchArtifact(
        preregistration=prereg_id,
        edits=edits,
        base_ref=base_ref,
        commit_sha=commit_sha,
        tree_sha=tree_sha,
    )


def pipeline(
    ledger: Ledger,
    target_repo: tuple[Path, str],
    envspec: EnvSpec,
    runner: SubprocessRunner,
    patch_content: str = CORRECT_PATCH,
):
    """File mandate -> hypothesis -> prereg -> patch -> experiment result.

    Returns (mandate_id, hypothesis, prereg, patch, result) with everything
    except the result already appended; the result is returned unappended so
    tests can decide what to do with it.
    """
    repo, base_sha = target_repo
    mid = file_mandate(ledger, "fix the failing test in buggy_calc", repo)
    hyp = Hypothesis(claim="mean() has an off-by-one denominator", mandate=mid)
    hyp_id = ledger.append(hyp)
    prereg = Preregistration(
        hypothesis=hyp_id,
        serves=mid,
        criteria=CRITERIA,
        environment=envspec,
        base_ref=base_sha,
    )
    prereg_id = ledger.append(prereg)
    patch = make_patch(repo, base_sha, prereg_id, patch_content)
    ledger.append(patch)
    with Workspace.create(repo, base_sha) as ws:
        result = runner.run(prereg, patch, ws, ledger.signer())
    return mid, hyp, prereg, patch, result

import pytest

from swarm.artifacts import FileEdit
from swarm.execution.workspace import GitError, Workspace


def test_create_checks_out_base_ref(target_repo):
    repo, base_sha = target_repo
    with Workspace.create(repo, base_sha) as ws:
        assert ws.head_sha() == base_sha
        assert (ws.path / "buggy_calc" / "stats.py").exists()


def test_apply_edits_commits_and_returns_shas(target_repo):
    repo, base_sha = target_repo
    edits = [FileEdit(path="buggy_calc/stats.py", new_content="x = 1\n")]
    with Workspace.create(repo, base_sha) as ws:
        commit_sha, tree_sha = ws.apply_edits(edits)
        assert ws.head_sha() == commit_sha
        assert ws.read_text("buggy_calc/stats.py") == "x = 1\n"
    assert commit_sha != base_sha


def test_same_edits_produce_same_tree_sha(target_repo):
    repo, base_sha = target_repo
    edits = [FileEdit(path="buggy_calc/stats.py", new_content="x = 1\n")]
    shas = []
    for _ in range(2):
        with Workspace.create(repo, base_sha) as ws:
            _, tree_sha = ws.apply_edits(edits)
            shas.append(tree_sha)
    assert shas[0] == shas[1]


def test_edit_cannot_escape_workspace(target_repo):
    repo, base_sha = target_repo
    with Workspace.create(repo, base_sha) as ws:
        with pytest.raises(GitError, match="escapes"):
            ws.apply_edits([FileEdit(path="../evil.py", new_content="")])


def test_cleanup_removes_workspace(target_repo):
    repo, base_sha = target_repo
    ws = Workspace.create(repo, base_sha)
    path = ws.path
    ws.cleanup()
    assert not path.exists()

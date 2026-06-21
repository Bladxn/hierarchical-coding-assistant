import pytest

from conftest import CORRECT_PATCH, WRONG_PATCH, pipeline
import swarm.canon as canon_mod
from swarm.artifacts import Attack, Retraction
from swarm.canon import CanonRefused, canonize, evaluate
from swarm.execution.workspace import GitError, _git
from swarm.functions.replicator import replicate_result


def _full_setup(ledger, target_repo, envspec, runner, patch_content=CORRECT_PATCH):
    """Pipeline + appended result; returns (repo, prereg, result_id)."""
    repo, _ = target_repo
    _, _, prereg, _, result = pipeline(ledger, target_repo, envspec, runner, patch_content)
    rid = ledger.append(result)
    return repo, prereg, rid


def _replicate(ledger, repo, rid, runner):
    for artifact in replicate_result(
        ledger.view(), rid, target_repo=repo, runner=runner, signer=ledger.signer()
    ):
        ledger.append(artifact)


def _survive_attack(ledger, prereg):
    ledger.append(Attack(target=prereg.artifact_id, objections=[], verdict="survived"))


def test_full_gate_allows_and_lands_the_change(ledger, target_repo, envspec, runner):
    repo, prereg, rid = _full_setup(ledger, target_repo, envspec, runner)
    _replicate(ledger, repo, rid, runner)
    _survive_attack(ledger, prereg)

    assert evaluate(ledger, rid).allowed
    claim = canonize(ledger, rid, repo)
    assert claim.status == "satisfied"
    assert ledger.view().claim_for(rid) == claim
    # the fix actually landed on the target's main line
    assert "len(xs) - 1" not in (repo / "buggy_calc" / "stats.py").read_text()
    patch = ledger.get(ledger.get(rid).patch)
    assert _git(repo, "rev-parse", "HEAD^{tree}") == patch.tree_sha


def test_falsified_result_is_denied(ledger, target_repo, envspec, runner):
    repo, prereg, rid = _full_setup(ledger, target_repo, envspec, runner, WRONG_PATCH)
    _replicate(ledger, repo, rid, runner)
    _survive_attack(ledger, prereg)
    decision = evaluate(ledger, rid)
    assert not decision.allowed
    assert any("not corroborated" in r for r in decision.reasons)


def test_missing_replication_is_denied(ledger, target_repo, envspec, runner):
    repo, prereg, rid = _full_setup(ledger, target_repo, envspec, runner)
    _survive_attack(ledger, prereg)
    decision = evaluate(ledger, rid)
    assert not decision.allowed
    assert any("replication" in r for r in decision.reasons)
    with pytest.raises(CanonRefused):
        canonize(ledger, rid, repo)


def test_missing_attack_is_denied(ledger, target_repo, envspec, runner):
    repo, _, rid = _full_setup(ledger, target_repo, envspec, runner)
    _replicate(ledger, repo, rid, runner)
    decision = evaluate(ledger, rid)
    assert not decision.allowed
    assert any("adversarial attack" in r for r in decision.reasons)


def test_blocked_attack_is_denied(ledger, target_repo, envspec, runner):
    repo, prereg, rid = _full_setup(ledger, target_repo, envspec, runner)
    _replicate(ledger, repo, rid, runner)
    _survive_attack(ledger, prereg)
    ledger.append(Attack(target=prereg.artifact_id, objections=[], verdict="blocked"))
    decision = evaluate(ledger, rid)
    assert not decision.allowed
    assert any("blocked" in r for r in decision.reasons)


def test_retracted_result_is_denied(ledger, target_repo, envspec, runner):
    repo, prereg, rid = _full_setup(ledger, target_repo, envspec, runner)
    _replicate(ledger, repo, rid, runner)
    _survive_attack(ledger, prereg)
    ledger.append(Retraction(retracts=rid, reason="post-hoc audit"))
    decision = evaluate(ledger, rid)
    assert not decision.allowed
    assert any("retracted" in r for r in decision.reasons)


def test_stale_target_is_refused(ledger, target_repo, envspec, runner):
    repo, prereg, rid = _full_setup(ledger, target_repo, envspec, runner)
    _replicate(ledger, repo, rid, runner)
    _survive_attack(ledger, prereg)
    # the canon advances out from under the claim
    (repo / "NEWS.md").write_text("unrelated change\n")
    _git(repo, "add", "-A")
    _git(
        repo,
        "-c", "user.email=swarm@local",
        "-c", "user.name=swarm",
        "-c", "commit.gpgsign=false",
        "commit", "--quiet", "-m", "advance main",
    )
    with pytest.raises(CanonRefused, match="stale"):
        canonize(ledger, rid, repo)


def test_canonize_restores_target_when_final_commit_fails(
    ledger, target_repo, envspec, runner, monkeypatch
):
    repo, prereg, rid = _full_setup(ledger, target_repo, envspec, runner)
    _replicate(ledger, repo, rid, runner)
    _survive_attack(ledger, prereg)
    stats = repo / "buggy_calc" / "stats.py"
    original_content = stats.read_text()
    original_head = _git(repo, "rev-parse", "HEAD")
    real_git = canon_mod._git

    def fail_target_commit(cwd, *args):
        if cwd == repo and "commit" in args:
            raise GitError("forced commit failure")
        return real_git(cwd, *args)

    monkeypatch.setattr(canon_mod, "_git", fail_target_commit)

    with pytest.raises(GitError, match="forced commit failure"):
        canonize(ledger, rid, repo)

    assert stats.read_text() == original_content
    assert _git(repo, "rev-parse", "HEAD") == original_head
    assert _git(repo, "status", "--porcelain") == ""

"""Mechanical canonization: authority merges nothing, evidence merges everything.

`canonize()` is the single choke point through which any change reaches the
Canon (the target repo's main line). The gate is boolean and mechanical:

1. the result's verdict is "corroborated";
2. the preregistration's content hash matches what the runner recorded
   (the immutability tripwire);
3. at least one independent replication corroborates, and none retracts;
4. the preregistration survived an adversarial attack;
5. the target's HEAD is still the preregistered base ref (otherwise the
   claim is stale and must be re-established at the new ref).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from pydantic import BaseModel

from swarm.artifacts import Claim, ExperimentResult, Preregistration
from swarm.execution.workspace import GitError, _git
from swarm.hashing import content_hash
from swarm.ids import ArtifactId
from swarm.ledger import Ledger


class CanonDecision(BaseModel):
    allowed: bool
    reasons: list[str]


class CanonRefused(Exception):
    def __init__(self, decision: CanonDecision):
        self.decision = decision
        super().__init__("; ".join(decision.reasons))


def evaluate(ledger: Ledger, result_id: ArtifactId) -> CanonDecision:
    view = ledger.view()
    reasons: list[str] = []
    result: ExperimentResult = view.get(result_id)
    prereg: Preregistration = view.get(result.preregistration)

    if result.verdict != "corroborated":
        reasons.append(f"verdict is {result.verdict!r}, not corroborated")

    if content_hash(prereg) != result.prereg_hash:
        reasons.append(
            "preregistration hash mismatch: criteria changed after the run"
        )

    replications = view.replications_of(result_id)
    corroborating = [r for r in replications if r.verdict == "corroborated"]
    contradicting = [r for r in replications if r.verdict != "corroborated"]
    if not corroborating:
        reasons.append("no corroborating independent replication")
    if contradicting:
        reasons.append("a replication contradicts the result")
    if view.retraction_of(result_id) is not None:
        reasons.append("result has been retracted")
    if view.metaphysics_for(result_id) is not None:
        reasons.append(
            "result is quarantined as nondeterministic (metaphysics queue)"
        )

    attacks = view.attacks_on(result.preregistration)
    if not any(a.verdict == "survived" for a in attacks):
        reasons.append("preregistration has not survived an adversarial attack")
    if any(a.verdict == "blocked" for a in attacks):
        reasons.append("preregistration was blocked by an adversarial attack")

    return CanonDecision(allowed=not reasons, reasons=reasons)


def canonize(
    ledger: Ledger, result_id: ArtifactId, target_repo: Path | str
) -> Claim:
    decision = evaluate(ledger, result_id)
    target = Path(target_repo)

    view = ledger.view()
    result: ExperimentResult = view.get(result_id)
    prereg: Preregistration = view.get(result.preregistration)
    patch = view.get(result.patch)

    head = _git(target, "rev-parse", "HEAD")
    if decision.allowed and head != prereg.base_ref:
        decision = CanonDecision(
            allowed=False,
            reasons=[
                f"target advanced to {head[:12]} since base {prereg.base_ref[:12]}: "
                "claim is stale; re-run at the new ref"
            ],
        )
    if not decision.allowed:
        raise CanonRefused(decision)

    replications = [
        r.artifact_id
        for r in view.replications_of(result_id)
        if r.verdict == "corroborated"
    ]
    surviving = [
        a.artifact_id
        for a in view.attacks_on(result.preregistration)
        if a.verdict == "survived"
    ]
    claim = Claim(
        result=result_id,
        replications=replications,
        surviving_attacks=surviving,
        status="satisfied",
    )

    # Land the change: re-apply the pinned edits on the target's main line.
    # Stage only the pinned paths — `add -A` would sweep unrelated untracked
    # files (e.g. the repo-local .swarm-ledger) into the commit and the tree
    # check below would rightly refuse it.
    for edit in patch.edits:
        dest = target / edit.path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(edit.new_content)
    _git(target, "add", "--", *(edit.path for edit in patch.edits))
    _git(
        target,
        "-c",
        "user.email=swarm@local",
        "-c",
        "user.name=swarm",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "--quiet",
        "-m",
        f"Canonize {claim.artifact_id}: {result_id}",
    )
    new_tree = _git(target, "rev-parse", "HEAD^{tree}")
    if new_tree != patch.tree_sha:
        raise GitError(
            f"canonized tree {new_tree[:12]} does not match pinned {patch.tree_sha[:12]}"
        )
    ledger.append(claim)
    return claim

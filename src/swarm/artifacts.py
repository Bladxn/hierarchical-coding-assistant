"""The typed epistemic artifacts of the ledger (VISION.md §3).

All artifacts are frozen; identity is content-derived (see ids.py), so
nothing here is ever updated — supersession is expressed by appending new
artifacts (e.g. a Retraction).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from swarm.execution.envspec import EnvSpec
from swarm.execution.provenance import ForgedResultError, in_trusted_scope
from swarm.hashing import content_hash
from swarm.ids import ArtifactId, mint_id


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)

    @property
    def artifact_id(self) -> ArtifactId:
        return mint_id(self.kind, content_hash(self))  # type: ignore[attr-defined]


class Evidence(Frozen):
    """A reproducible fact with provenance: a command that was actually run."""

    command: str
    cwd: str = ""
    exit_code: int | None = None
    output_excerpt: str = ""
    file_ref: str = ""  # "path:line" when the evidence is a source location


class Exchange(Frozen):
    """One question/answer round with the intent oracle (the user)."""

    question: str
    answer: str


class Mandate(Frozen):
    """The user's goal, verbatim. The axiom: interpreted, never falsified."""

    kind: Literal["mandate"] = "mandate"
    stated_goal: str
    target_repo: str
    base_ref: str
    ratified_criteria: list[ArtifactId] = []
    clarifications: list[Exchange] = []


class Observation(Frozen):
    """A fact about the system, backed exclusively by executed evidence."""

    kind: Literal["observation"] = "observation"
    statement: str
    evidence: list[Evidence] = Field(min_length=1)
    observed_at: str  # git sha the facts are pinned to
    mandate: ArtifactId


class Hypothesis(Frozen):
    """A falsifiable proposal. Rivals are linked one-directionally (later
    hypotheses cite earlier ones; ids are content-derived, so symmetric
    links would be circular)."""

    kind: Literal["hypothesis"] = "hypothesis"
    claim: str
    explains: list[ArtifactId] = []
    rivals: list[ArtifactId] = []
    prior: float = Field(default=0.5, ge=0.0, le=1.0)
    mandate: ArtifactId


class TestCriterion(Frozen):
    """A pytest node that must pass."""

    __test__ = False  # keep pytest from collecting this as a test class

    ctype: Literal["test"] = "test"
    node_id: str  # e.g. "tests/test_stats.py::test_mean"
    must: Literal["pass"] = "pass"


class CommandCriterion(Frozen):
    """A command whose exit code must match."""

    ctype: Literal["command"] = "command"
    argv: list[str] = Field(min_length=1)
    expect_exit: int = 0


Criterion = Annotated[TestCriterion | CommandCriterion, Field(discriminator="ctype")]


class Preregistration(Frozen):
    """Success criteria committed before implementation. Immutable once
    filed: the id is the content hash, and runners re-record the hash so
    canonization can detect any sleight of hand."""

    kind: Literal["preregistration"] = "preregistration"
    hypothesis: ArtifactId
    serves: ArtifactId  # the Mandate this traces to
    criteria: list[Criterion] = Field(min_length=1)
    environment: EnvSpec
    base_ref: str


class FileEdit(Frozen):
    """A whole-file edit (full replacement content)."""

    path: str
    new_content: str


class PatchArtifact(Frozen):
    """A candidate change, pinned to the exact tree it produces."""

    kind: Literal["patch"] = "patch"
    preregistration: ArtifactId
    edits: list[FileEdit] = Field(min_length=1)
    base_ref: str
    commit_sha: str
    tree_sha: str


class CriterionOutcome(Frozen):
    criterion_index: int
    passed: bool
    detail: str = ""
    infra_error: bool = False  # the criterion could not be evaluated cleanly


class ExecutionProof(Frozen):
    """Receipt of a real run, HMAC-signed by the runner."""

    runner: str
    env_hash: str
    started: datetime
    finished: datetime
    argv: list[str] = []
    exit_code: int | None = None
    stdout_sha256: str = ""
    signature: str = ""


Verdict = Literal["corroborated", "falsified", "inconclusive"]


class ExperimentResult(Frozen):
    """What actually happened. Constructable only inside a trusted scope
    (see execution/provenance.py) and accepted by the ledger only with a
    valid signature."""

    kind: Literal["experiment_result"] = "experiment_result"
    preregistration: ArtifactId
    prereg_hash: str  # content hash of the prereg as the runner loaded it
    patch: ArtifactId
    artifacts: str  # commit sha of the tree the experiment ran against
    outcomes: list[CriterionOutcome]
    verdict: Verdict
    proof: ExecutionProof
    replication_of: ArtifactId | None = None

    @model_validator(mode="after")
    def _only_from_execution(self) -> "ExperimentResult":
        if not in_trusted_scope():
            raise ForgedResultError(
                "ExperimentResult may only be constructed by a runner "
                "(runner_scope) or re-validated by the ledger (from_ledger_scope). "
                "Generated text is never evidence."
            )
        return self


class Objection(Frozen):
    category: Literal["vacuous", "gameable", "untraceable", "underspecified"]
    description: str
    blocking: bool = False


class Attack(Frozen):
    """An adversarial review. Pre-implementation attacks target the
    preregistration itself (the cheapest place to kill bad criteria)."""

    kind: Literal["attack"] = "attack"
    target: ArtifactId
    objections: list[Objection] = []
    verdict: Literal["survived", "blocked"]


class Claim(Frozen):
    """A corroborated, replicated, adversary-survived result."""

    kind: Literal["claim"] = "claim"
    result: ArtifactId
    replications: list[ArtifactId] = Field(min_length=1)
    surviving_attacks: list[ArtifactId] = Field(min_length=1)
    status: Literal["pending", "satisfied", "retracted"]


class Retraction(Frozen):
    """Supersession of a previously accepted result (e.g. failed replication)."""

    kind: Literal["retraction"] = "retraction"
    retracts: ArtifactId
    reason: str


class MetaphysicsTicket(Frozen):
    """A quarantined nondeterministic result (VISION §6).

    Filed when clean-room replications of the same prereg+patch disagree
    with *each other*: the result is neither corroborated nor refuted —
    the universe under study is misbehaving. The result is parked for
    investigation instead of being retracted or canonized."""

    kind: Literal["metaphysics"] = "metaphysics"
    result: ArtifactId  # the quarantined original ExperimentResult
    verdicts: list[Verdict] = Field(min_length=2)  # original first, then replications
    reason: str


Artifact = Annotated[
    Union[
        Mandate,
        Observation,
        Hypothesis,
        Preregistration,
        PatchArtifact,
        ExperimentResult,
        Attack,
        Claim,
        Retraction,
        MetaphysicsTicket,
    ],
    Field(discriminator="kind"),
]

ARTIFACT_ADAPTER: TypeAdapter = TypeAdapter(Artifact)

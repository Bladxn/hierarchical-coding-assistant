"""Structured-output schemas for provider responses.

These are pre-ledger *drafts* — the epistemic functions turn them into
real artifacts. Constraints that encode epistemics live in the schema
itself: e.g. HypothesisPair's min_length=2 enforces "two hypotheses
minimum; one hypothesis is a bias with confidence."
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from swarm.artifacts import Criterion, FileEdit, Objection


class ObservationDraft(BaseModel):
    statements: list[str] = Field(
        min_length=1,
        description="Concise factual statements, each directly supported by the evidence shown.",
    )


class HypothesisDraft(BaseModel):
    claim: str = Field(description="A falsifiable explanation or design proposal.")
    prior: float = Field(ge=0.0, le=1.0, description="Estimated probability of surviving experiment.")


class HypothesisPair(BaseModel):
    hypotheses: list[HypothesisDraft] = Field(
        min_length=2,
        description="At least two rival hypotheses. A lone hypothesis is a bias, not a theory.",
    )


class PreregDraft(BaseModel):
    criteria: list[Criterion] = Field(
        min_length=1,
        description="Falsifiable success criteria, committed before any implementation.",
    )
    rationale: str = Field(
        default="",
        description=(
            "Criterion-to-mandate mapping: explain what each criterion proves "
            "and what outcome would falsify the hypothesis."
        ),
    )


class PatchDraft(BaseModel):
    edits: list[FileEdit] = Field(
        min_length=1, description="Whole-file edits implementing the hypothesis."
    )
    rationale: str = ""


class AttackDraft(BaseModel):
    objections: list[Objection] = Field(
        default_factory=list,
        description="Ways the preregistered criteria could pass while violating the mandate.",
    )

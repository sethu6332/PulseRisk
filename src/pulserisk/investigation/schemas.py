"""Pydantic contracts for the evidence-grounded investigation analyst."""

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class InvestigationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=5, max_length=1200)

    @field_validator("question")
    @classmethod
    def normalize_question(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 5:
            raise ValueError(
                "question must contain at least five non-whitespace characters."
            )
        return value


class SourceReference(BaseModel):
    source_ref: str
    source_type: Literal[
        "incident",
        "alert",
        "candle",
        "feature",
        "model_score",
        "analytics",
        "historical_incident",
        "research_document",
    ]
    record_id: int | None = None
    document_path: str | None = None
    symbol: str | None = None
    timestamp: datetime | None = None
    label: str
    excerpt: str
    similarity_score: float | None = None


class ObservedFact(BaseModel):
    category: str
    label: str
    value: str
    source_refs: list[str] = Field(min_length=1)


class CitedStatement(BaseModel):
    """LLM-generated qualitative statement that must carry source references."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=3, max_length=1200)
    source_refs: list[str] = Field(min_length=1, max_length=12)

    @field_validator("text")
    @classmethod
    def no_generated_market_numbers(cls, value: str) -> str:
        value = value.strip()
        if re.search(r"\d", value):
            raise ValueError(
                "LLM narrative must not generate numeric market facts; "
                "use the database-sourced observed facts instead."
            )
        return value

    @field_validator("source_refs")
    @classmethod
    def unique_source_refs(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("source_refs must be unique.")
        return value


class InvestigationDraft(BaseModel):
    """Strict LLM response format; numeric facts are returned separately."""

    model_config = ConfigDict(extra="forbid")

    summary: CitedStatement
    historical_comparisons: list[CitedStatement] = Field(
        default_factory=list,
        max_length=8,
    )
    hypotheses: list[CitedStatement] = Field(default_factory=list, max_length=8)
    limitations: list[CitedStatement] = Field(default_factory=list, max_length=8)
    insufficient_evidence: bool = False


class InvestigationResponse(BaseModel):
    symbol: str
    incident_id: int
    question: str
    summary: CitedStatement
    observed_facts: list[ObservedFact]
    historical_comparisons: list[CitedStatement]
    hypotheses: list[CitedStatement]
    limitations: list[CitedStatement]
    missing_evidence: list[str]
    insufficient_evidence: bool
    source_references: list[SourceReference]
    generated_at: datetime

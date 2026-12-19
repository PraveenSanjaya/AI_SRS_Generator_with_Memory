"""Validated structured outputs for every AI workflow."""
from typing import Literal

from pydantic import BaseModel, Field

ReqType = Literal["functional", "non_functional", "interface", "data", "constraint"]


class EvidenceRef(BaseModel):
    chunk_id: str
    quote: str = Field(min_length=3, max_length=1000)


class ExtractedRequirement(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    description: str = Field(min_length=3)
    type: ReqType
    priority: Literal["high", "medium", "low"] = "medium"
    actors: list[str] = []
    acceptance_criteria: list[str] = []
    assumptions: list[str] = []
    origin: Literal["source_statement", "ai_suggestion"] = "source_statement"
    evidence: list[EvidenceRef] = []


class ExtractionOutput(BaseModel):
    requirements: list[ExtractedRequirement]


class QuestionOut(BaseModel):
    question: str
    why_it_matters: str
    critical: bool = False
    dedupe_key: str
    requirement_ref: str | None = None
    chunk_id: str | None = None


class QuestionsOutput(BaseModel):
    questions: list[QuestionOut]


class DecisionOut(BaseModel):
    category: Literal["scope", "actor", "constraint", "decision", "open_issue"] = "decision"
    topic: str
    statement: str


class RequirementUpdate(BaseModel):
    requirement_ref: str
    add_acceptance_criteria: list[str] = []


class AnswerOutput(BaseModel):
    decision: DecisionOut | None = None
    requirement_updates: list[RequirementUpdate] = []
    follow_up_needed: bool = False


class PairClassification(BaseModel):
    relation: Literal["duplicate", "contradiction", "unrelated"]
    rationale: str


class MemorySummaryOutput(BaseModel):
    scope: list[str] = []
    actors: list[str] = []
    constraints: list[str] = []
    decisions: list[str] = []
    open_issues: list[str] = []


class Definition(BaseModel):
    term: str
    definition: str


class SrsNarrative(BaseModel):
    purpose: str
    scope: str
    perspective: str
    definitions: list[Definition] = []


class IssueDraft(BaseModel):
    title: str = Field(max_length=250)
    body: str
    labels: list[str] = []


class ChatCitation(BaseModel):
    source_title: str
    location: str
    quote: str


class ChatResponse(BaseModel):
    reply: str
    citations: list[ChatCitation] = []
    suggested_followups: list[str] = []

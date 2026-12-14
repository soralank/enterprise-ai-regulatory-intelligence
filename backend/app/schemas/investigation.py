from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.transaction import TransactionInput
from backend.app.schemas.validation import ValidationException

NonEmptyString = Annotated[str, Field(min_length=1)]


class ValidatedExceptionRecord(BaseModel):
    exception: ValidationException
    transaction: TransactionInput
    created_at: datetime


class EvidenceDocument(BaseModel):
    evidence_id: str
    title: str
    source_uri: str
    excerpt: str


class EvidenceReference(BaseModel):
    evidence_id: NonEmptyString
    relevance: NonEmptyString


class InvestigationFindings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    likely_root_cause: NonEmptyString
    analysis: NonEmptyString
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    evidence_references: list[EvidenceReference] = Field(default_factory=list)
    recommended_actions: list[NonEmptyString] = Field(min_length=1)
    uncertainties: list[NonEmptyString] = Field(default_factory=list)


class InvestigationResult(BaseModel):
    investigation_id: str
    exception_id: str
    status: Literal["COMPLETED"] = "COMPLETED"
    prompt_version: str
    findings: InvestigationFindings
    evidence: list[EvidenceDocument]
    created_at: datetime

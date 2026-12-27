from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from backend.app.schemas.exceptions import ExceptionListItem


class DashboardPeriod(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: datetime = Field(alias="from")
    to: datetime


class DashboardDailySubmissionCount(BaseModel):
    date: date
    total_count: int = Field(ge=0)
    valid_count: int = Field(ge=0)
    invalid_count: int = Field(ge=0)


class DashboardDailyCount(BaseModel):
    date: date
    count: int = Field(ge=0)


class DashboardSeverityCount(BaseModel):
    severity: str
    count: int = Field(ge=0)


class DashboardStatusCount(BaseModel):
    status: str
    count: int = Field(ge=0)


class DashboardSubmissions(BaseModel):
    total_count: int = Field(ge=0)
    valid_count: int = Field(ge=0)
    invalid_count: int = Field(ge=0)
    daily: list[DashboardDailySubmissionCount]


class DashboardExceptions(BaseModel):
    total_count: int = Field(ge=0)
    not_recorded_count: int = Field(ge=0)
    by_severity: list[DashboardSeverityCount]
    daily: list[DashboardDailyCount]
    recent: list[ExceptionListItem]


class DashboardInvestigations(BaseModel):
    total_count: int = Field(ge=0)
    by_status: list[DashboardStatusCount]
    daily: list[DashboardDailyCount]


class DashboardCurrentTransactions(BaseModel):
    valid_count: int = Field(ge=0)


class DashboardKnowledgeBase(BaseModel):
    document_count: int = Field(ge=0)
    documents_by_status: list[DashboardStatusCount]
    chunk_count: int = Field(ge=0)


class DashboardSummaryResponse(BaseModel):
    generated_at: datetime
    period: DashboardPeriod
    submissions: DashboardSubmissions
    exceptions: DashboardExceptions
    investigations: DashboardInvestigations
    current_transactions: DashboardCurrentTransactions
    knowledge_base: DashboardKnowledgeBase

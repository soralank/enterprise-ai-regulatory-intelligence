from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class SubmissionRowError(BaseModel):
    code: str
    field: str | None = None
    message: str


class SubmissionItemResponse(BaseModel):
    row_number: int = Field(ge=1)
    status: Literal["VALID", "INVALID"]
    errors: list[SubmissionRowError]


class SubmissionSummary(BaseModel):
    submission_id: str
    client_id: str
    source_channel: Literal["WEB_PORTAL", "SFTP"]
    file_name: str
    file_format: Literal["CSV", "XML", "ZIP"]
    sha256: str
    byte_size: int
    status: Literal["QUEUED", "PROCESSING", "COMPLETED", "FAILED"]
    total_rows: int
    valid_rows: int
    invalid_rows: int
    error_message: str | None
    created_at: datetime
    processing_started_at: datetime | None
    completed_at: datetime | None


class SubmissionDetail(SubmissionSummary):
    items: list[SubmissionItemResponse]
    item_count: int
    items_page: int
    items_page_size: int


class SubmissionListResponse(BaseModel):
    items: list[SubmissionSummary]
    page: int
    page_size: int
    total_count: int
    total_pages: int

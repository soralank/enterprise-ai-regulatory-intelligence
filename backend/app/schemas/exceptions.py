from datetime import datetime

from pydantic import BaseModel, Field


class ExceptionListItem(BaseModel):
    message_error_id: int = Field(ge=1)
    message_id: int = Field(ge=1)
    exception_id: str | None
    error_code: str = Field(min_length=1)
    severity: str = Field(min_length=1)
    field: str | None
    description: str
    created_at: datetime
    uti: str | None
    investigation_id: str | None
    investigation_status: str = Field(
        min_length=1,
        description=(
            "The latest persisted investigation status. NOT_RECORDED is an API "
            "marker meaning no related investigation row exists; it is not a "
            "stored lifecycle state and does not mean no attempt was made."
        ),
    )


class ExceptionListResponse(BaseModel):
    items: list[ExceptionListItem]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total_count: int = Field(ge=0)
    total_pages: int = Field(ge=0)

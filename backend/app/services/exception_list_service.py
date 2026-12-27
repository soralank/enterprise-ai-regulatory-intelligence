from typing import Any, Protocol

from backend.app.schemas.exceptions import (
    ExceptionListItem,
    ExceptionListResponse,
)


class ExceptionListRepository(Protocol):
    def list_exceptions(
        self,
        *,
        page: int,
        page_size: int,
        error_code: str | None = None,
        severity: str | None = None,
        investigation_status: str | None = None,
        client_id: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]: ...


class ExceptionListService:
    def __init__(self, repository: ExceptionListRepository) -> None:
        self._repository = repository

    def list_exceptions(
        self,
        *,
        page: int,
        page_size: int,
        error_code: str | None = None,
        severity: str | None = None,
        investigation_status: str | None = None,
        client_id: str | None = None,
    ) -> ExceptionListResponse:
        rows, total_count = self._repository.list_exceptions(
            page=page,
            page_size=page_size,
            error_code=error_code,
            severity=severity,
            investigation_status=investigation_status,
            client_id=client_id,
        )
        return ExceptionListResponse(
            items=[ExceptionListItem.model_validate(row) for row in rows],
            page=page,
            page_size=page_size,
            total_count=total_count,
            total_pages=(total_count + page_size - 1) // page_size,
        )

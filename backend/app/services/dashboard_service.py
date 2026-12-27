from datetime import date, datetime, timedelta, timezone
from typing import Any

from backend.app.schemas.dashboard import (
    DashboardCurrentTransactions,
    DashboardDailyCount,
    DashboardDailySubmissionCount,
    DashboardExceptions,
    DashboardInvestigations,
    DashboardKnowledgeBase,
    DashboardPeriod,
    DashboardSeverityCount,
    DashboardStatusCount,
    DashboardSubmissions,
    DashboardSummaryResponse,
)
from backend.app.schemas.exceptions import ExceptionListItem
from backend.app.services.dashboard_repository import DashboardRepository

MAX_REPORTING_PERIOD = timedelta(days=366)


class DashboardDateRangeError(ValueError):
    """Raised when dashboard period parameters do not form a valid range."""


class DashboardService:
    def __init__(self, repository: DashboardRepository) -> None:
        self._repository = repository

    def get_summary(
        self,
        *,
        start_at: datetime | None,
        end_at: datetime | None,
        recent_limit: int,
        client_id: str | None = None,
    ) -> DashboardSummaryResponse:
        generated_at = _utc_now()
        start_at, end_at = _normalize_period(
            generated_at=generated_at,
            start_at=start_at,
            end_at=end_at,
        )
        data = self._repository.get_summary_data(
            start_at=start_at,
            end_at=end_at,
            recent_limit=recent_limit,
            client_id=client_id,
        )
        days = _period_days(start_at, end_at)

        submission_totals = {"VALID": 0, "INVALID": 0}
        submission_daily = {
            day: {"VALID": 0, "INVALID": 0}
            for day in days
        }
        for row in data["submissions"]:
            status = row["status"]
            if status not in submission_totals:
                raise RuntimeError(
                    f"Unsupported persisted submission status: {status}"
                )
            count = int(row["record_count"])
            day = _as_date(row["activity_date"])
            submission_totals[status] += count
            submission_daily[day][status] += count

        exception_total = 0
        not_recorded_total = 0
        exception_severity: dict[str, int] = {}
        exception_daily = {day: 0 for day in days}
        for row in data["exceptions"]:
            severity = str(row["severity"])
            count = int(row["record_count"])
            not_recorded_total += int(row["not_recorded_count"])
            exception_total += count
            exception_severity[severity] = (
                exception_severity.get(severity, 0) + count
            )
            exception_daily[_as_date(row["activity_date"])] += count

        investigation_total = 0
        investigation_status: dict[str, int] = {}
        investigation_daily = {day: 0 for day in days}
        for row in data["investigations"]:
            status = str(row["status"])
            count = int(row["record_count"])
            investigation_total += count
            investigation_status[status] = (
                investigation_status.get(status, 0) + count
            )
            investigation_daily[_as_date(row["activity_date"])] += count

        knowledge_statuses: dict[str, int] = {}
        knowledge_document_count = 0
        knowledge_chunk_count = 0
        for row in data["knowledge_base"]:
            status = str(row["status"])
            document_count = int(row["document_count"])
            knowledge_statuses[status] = document_count
            knowledge_document_count += document_count
            knowledge_chunk_count += int(row["chunk_count"])

        return DashboardSummaryResponse(
            generated_at=generated_at,
            period=DashboardPeriod(from_=start_at, to=end_at),
            submissions=DashboardSubmissions(
                total_count=sum(submission_totals.values()),
                valid_count=submission_totals["VALID"],
                invalid_count=submission_totals["INVALID"],
                daily=[
                    DashboardDailySubmissionCount(
                        date=day,
                        total_count=counts["VALID"] + counts["INVALID"],
                        valid_count=counts["VALID"],
                        invalid_count=counts["INVALID"],
                    )
                    for day, counts in submission_daily.items()
                ],
            ),
            exceptions=DashboardExceptions(
                total_count=exception_total,
                not_recorded_count=not_recorded_total,
                by_severity=[
                    DashboardSeverityCount(
                        severity=severity,
                        count=count,
                    )
                    for severity, count in sorted(exception_severity.items())
                ],
                daily=[
                    DashboardDailyCount(date=day, count=count)
                    for day, count in exception_daily.items()
                ],
                recent=[
                    _exception_list_item(row)
                    for row in data["recent_exceptions"]
                ],
            ),
            investigations=DashboardInvestigations(
                total_count=investigation_total,
                by_status=[
                    DashboardStatusCount(status=status, count=count)
                    for status, count in sorted(investigation_status.items())
                ],
                daily=[
                    DashboardDailyCount(date=day, count=count)
                    for day, count in investigation_daily.items()
                ],
            ),
            current_transactions=DashboardCurrentTransactions(
                valid_count=int(data["current_valid_count"])
            ),
            knowledge_base=DashboardKnowledgeBase(
                document_count=knowledge_document_count,
                documents_by_status=[
                    DashboardStatusCount(status=status, count=count)
                    for status, count in sorted(knowledge_statuses.items())
                ],
                chunk_count=knowledge_chunk_count,
            ),
        )

    def close(self) -> None:
        self._repository.close()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_period(
    *,
    generated_at: datetime,
    start_at: datetime | None,
    end_at: datetime | None,
) -> tuple[datetime, datetime]:
    if (start_at is None) != (end_at is None):
        raise DashboardDateRangeError(
            "Both 'from' and 'to' must be supplied together."
        )

    if start_at is None or end_at is None:
        return generated_at - timedelta(days=30), generated_at

    if not _is_timezone_aware(start_at) or not _is_timezone_aware(end_at):
        raise DashboardDateRangeError(
            "The 'from' and 'to' values must include a timezone."
        )

    normalized_start = start_at.astimezone(timezone.utc)
    normalized_end = end_at.astimezone(timezone.utc)
    if normalized_start >= normalized_end:
        raise DashboardDateRangeError(
            "'from' must be earlier than 'to'."
        )
    if normalized_end - normalized_start > MAX_REPORTING_PERIOD:
        raise DashboardDateRangeError(
            "The reporting period cannot exceed 366 days."
        )
    return normalized_start, normalized_end


def _is_timezone_aware(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() is not None


def _period_days(start_at: datetime, end_at: datetime) -> list[date]:
    current_day = start_at.date()
    last_day = (end_at - timedelta(microseconds=1)).date()
    days: list[date] = []
    while current_day <= last_day:
        days.append(current_day)
        current_day += timedelta(days=1)
    return days


def _as_date(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _exception_list_item(row: dict[str, Any]) -> ExceptionListItem:
    values = dict(row)
    created_at = values["created_at"]
    if not isinstance(created_at, datetime):
        created_at = datetime.fromisoformat(str(created_at))
    if not _is_timezone_aware(created_at):
        created_at = created_at.replace(tzinfo=timezone.utc)
    else:
        created_at = created_at.astimezone(timezone.utc)
    values["created_at"] = created_at
    return ExceptionListItem.model_validate(values)

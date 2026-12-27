from collections.abc import Callable
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, bindparam, create_engine, text
from sqlalchemy.engine import Engine, make_url

from backend.app.core.config import settings


class DashboardRepository:
    """Read-only aggregate queries for the operations dashboard."""

    def __init__(self, database_url: str | None = None) -> None:
        url = make_url(database_url or settings.database_url)
        if url.drivername in {"postgres", "postgresql"}:
            url = url.set(drivername="postgresql+psycopg")

        connect_args: dict[str, Any] = {}
        if url.get_backend_name() == "sqlite":
            connect_args["check_same_thread"] = False

        self._engine: Engine = create_engine(
            url,
            pool_pre_ping=True,
            connect_args=connect_args,
        )

    def get_summary_data(
        self,
        *,
        start_at: datetime,
        end_at: datetime,
        recent_limit: int,
        client_id: str | None = None,
    ) -> dict[str, Any]:
        client_filter = " AND messages.client_id = :client_id" if client_id else ""
        error_client_filter = (
            " AND owned_messages.client_id = :client_id" if client_id else ""
        )
        day_expression = self._utc_day_expression
        submission_day = day_expression("messages.received_ts")
        exception_day = day_expression("errors.created_ts")
        investigation_day = day_expression("investigations.created_at")
        period_latest_investigation_cte = f"""
            WITH period_errors AS (
                SELECT errors.id
                FROM eairi_message_errors AS errors
                JOIN eairi_messages AS messages ON messages.id = errors.message_id
                WHERE errors.created_ts >= :start_at
                  AND errors.created_ts < :end_at
                  {client_filter}
            ),
            ranked_investigations AS (
                SELECT
                    investigations.message_error_id,
                    investigations.investigation_id,
                    investigations.status,
                    ROW_NUMBER() OVER (
                        PARTITION BY investigations.message_error_id
                        ORDER BY
                            investigations.created_at DESC,
                            investigations.investigation_id DESC
                    ) AS investigation_rank
                FROM eairi_investigations AS investigations
                JOIN period_errors
                  ON period_errors.id = investigations.message_error_id
            ),
            latest_investigation AS (
                SELECT message_error_id, investigation_id, status
                FROM ranked_investigations
                WHERE investigation_rank = 1
            )
        """
        date_parameters = {
            "start_at": start_at,
            "end_at": end_at,
            **({"client_id": client_id} if client_id else {}),
        }

        with self._engine.connect() as connection:
            if self._engine.dialect.name == "postgresql":
                connection = connection.execution_options(
                    isolation_level="REPEATABLE READ"
                )
            with connection.begin():
                submission_rows = connection.execute(
                    self._date_range_query(
                        f"""
                        SELECT
                            {submission_day} AS activity_date,
                            messages.status AS status,
                            COUNT(*) AS record_count
                        FROM eairi_messages AS messages
                        WHERE messages.received_ts >= :start_at
                          AND messages.received_ts < :end_at
                          {client_filter}
                        GROUP BY activity_date, messages.status
                        ORDER BY activity_date, messages.status
                        """
                    ),
                    date_parameters,
                ).mappings().all()

                exception_rows = connection.execute(
                    self._date_range_query(
                        f"""
                        {period_latest_investigation_cte}
                        SELECT
                            {exception_day} AS activity_date,
                            errors.severity AS severity,
                            COUNT(*) AS record_count,
                            SUM(
                                CASE
                                    WHEN latest_investigation.investigation_id
                                         IS NULL THEN 1
                                    ELSE 0
                                END
                            ) AS not_recorded_count
                        FROM eairi_message_errors AS errors
                        LEFT JOIN latest_investigation
                          ON latest_investigation.message_error_id = errors.id
                        WHERE errors.created_ts >= :start_at
                          AND errors.created_ts < :end_at
                          AND EXISTS (
                              SELECT 1 FROM eairi_messages AS owned_messages
                              WHERE owned_messages.id = errors.message_id
                              {error_client_filter}
                          )
                        GROUP BY activity_date, errors.severity
                        ORDER BY activity_date, errors.severity
                        """
                    ),
                    date_parameters,
                ).mappings().all()

                investigation_rows = connection.execute(
                    self._date_range_query(
                        f"""
                        SELECT
                            {investigation_day} AS activity_date,
                            investigations.status AS status,
                            COUNT(*) AS record_count
                        FROM eairi_investigations AS investigations
                        JOIN eairi_message_errors AS errors
                          ON errors.id = investigations.message_error_id
                        JOIN eairi_messages AS messages
                          ON messages.id = errors.message_id
                        WHERE investigations.created_at >= :start_at
                          AND investigations.created_at < :end_at
                          {client_filter}
                        GROUP BY activity_date, investigations.status
                        ORDER BY activity_date, investigations.status
                        """
                    ),
                    date_parameters,
                ).mappings().all()

                recent_exception_rows = connection.execute(
                    self._date_range_query(
                        f"""
                        {period_latest_investigation_cte}
                        SELECT
                            errors.id AS message_error_id,
                            errors.message_id AS message_id,
                            errors.exception_id AS exception_id,
                            errors.error_code AS error_code,
                            errors.severity AS severity,
                            errors.field AS field,
                            errors.error_description AS description,
                            errors.created_ts AS created_at,
                            messages.uti AS uti,
                            latest_investigation.investigation_id
                                AS investigation_id,
                            CASE
                                WHEN latest_investigation.investigation_id
                                     IS NULL THEN 'NOT_RECORDED'
                                ELSE latest_investigation.status
                            END AS investigation_status
                        FROM eairi_message_errors AS errors
                        JOIN eairi_messages AS messages
                          ON messages.id = errors.message_id
                        LEFT JOIN latest_investigation
                          ON latest_investigation.message_error_id = errors.id
                        WHERE errors.created_ts >= :start_at
                          AND errors.created_ts < :end_at
                          {client_filter}
                        ORDER BY errors.created_ts DESC, errors.id DESC
                        LIMIT :recent_limit
                        """
                    ),
                    {**date_parameters, "recent_limit": recent_limit},
                ).mappings().all()

                current_valid_count = connection.execute(
                    text(f"""
                        SELECT COUNT(*)
                        FROM eairi_transaction_current AS current_rows
                        JOIN eairi_messages AS messages
                          ON messages.id = current_rows.id
                        WHERE current_rows.status = 'VALID'
                          {client_filter}
                    """)
                ).scalar_one()

                knowledge_rows = connection.execute(
                    text("""
                        SELECT
                            documents.status AS status,
                            COUNT(DISTINCT documents.id) AS document_count,
                            COUNT(chunks.id) AS chunk_count
                        FROM eairi_knowledge_documents AS documents
                        LEFT JOIN eairi_knowledge_chunks AS chunks
                          ON chunks.document_id = documents.id
                        GROUP BY documents.status
                        ORDER BY documents.status
                    """)
                ).mappings().all()

        return {
            "submissions": [dict(row) for row in submission_rows],
            "exceptions": [dict(row) for row in exception_rows],
            "investigations": [dict(row) for row in investigation_rows],
            "recent_exceptions": [
                dict(row) for row in recent_exception_rows
            ],
            "current_valid_count": current_valid_count,
            "knowledge_base": [dict(row) for row in knowledge_rows],
        }

    @property
    def _utc_day_expression(self) -> Callable[[str], str]:
        if self._engine.dialect.name == "postgresql":
            return lambda column: (
                f"CAST(date_trunc('day', {column} AT TIME ZONE 'UTC') AS DATE)"
            )
        if self._engine.dialect.name == "sqlite":
            return lambda column: f"date({column})"
        raise RuntimeError(
            "Dashboard aggregation supports PostgreSQL and SQLite."
        )

    @staticmethod
    def _date_range_query(statement: str):
        return text(statement).bindparams(
            bindparam("start_at", type_=DateTime(timezone=True)),
            bindparam("end_at", type_=DateTime(timezone=True)),
        )

    def close(self) -> None:
        self._engine.dispose()

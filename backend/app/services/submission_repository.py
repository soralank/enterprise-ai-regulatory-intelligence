from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url

from backend.app.core.config import settings


class SubmissionRepository:
    def __init__(self, database_url: str | None = None) -> None:
        url = make_url(database_url or settings.database_url)
        if url.drivername in {"postgres", "postgresql"}:
            url = url.set(drivername="postgresql+psycopg")
        if url.get_backend_name() != "postgresql":
            raise RuntimeError("Submission tracking requires PostgreSQL.")
        self._engine: Engine = create_engine(url, pool_pre_ping=True)

    def create(
        self,
        *,
        submission_id: str,
        client_id: str,
        source_channel: str,
        file_name: str,
        file_format: str,
        storage_key: str,
        sha256: str,
        byte_size: int,
    ) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO eairi_transaction_submissions
                        (submission_id, client_id, source_channel, file_name,
                         file_format, storage_key, sha256, byte_size, status)
                    VALUES
                        (:submission_id, :client_id, :source_channel, :file_name,
                         :file_format, :storage_key, :sha256, :byte_size, 'QUEUED')
                    """
                ),
                {
                    "submission_id": submission_id,
                    "client_id": client_id,
                    "source_channel": source_channel,
                    "file_name": file_name,
                    "file_format": file_format,
                    "storage_key": storage_key,
                    "sha256": sha256,
                    "byte_size": byte_size,
                },
            )

    def mark_processing(self, submission_id: str) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE eairi_transaction_submissions
                    SET status = 'PROCESSING',
                        processing_started_at = :now,
                        error_message = NULL
                    WHERE submission_id = :submission_id
                    """
                ),
                {"submission_id": submission_id, "now": _utc_now()},
            )

    def save_items(
        self,
        submission_id: str,
        items: list[dict[str, Any]],
    ) -> None:
        if not items:
            return
        with self._engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO eairi_transaction_submission_items
                        (submission_id, row_number, message_id, status, errors)
                    VALUES
                        (:submission_id, :row_number, :message_id, :status,
                         CAST(:errors AS jsonb))
                    """
                ),
                [
                    {
                        "submission_id": submission_id,
                        "row_number": item["row_number"],
                        "message_id": item.get("message_id"),
                        "status": item["status"],
                        "errors": json.dumps(item.get("errors", [])),
                    }
                    for item in items
                ],
            )

    def complete(
        self,
        submission_id: str,
        *,
        total_rows: int,
        valid_rows: int,
        invalid_rows: int,
    ) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE eairi_transaction_submissions
                    SET status = 'COMPLETED', total_rows = :total_rows,
                        valid_rows = :valid_rows, invalid_rows = :invalid_rows,
                        completed_at = :now, error_message = NULL
                    WHERE submission_id = :submission_id
                    """
                ),
                {
                    "submission_id": submission_id,
                    "total_rows": total_rows,
                    "valid_rows": valid_rows,
                    "invalid_rows": invalid_rows,
                    "now": _utc_now(),
                },
            )

    def fail(self, submission_id: str, message: str) -> None:
        with self._engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE eairi_transaction_submissions
                    SET status = 'FAILED', error_message = :message,
                        completed_at = :now
                    WHERE submission_id = :submission_id
                    """
                ),
                {
                    "submission_id": submission_id,
                    "message": message[:1000],
                    "now": _utc_now(),
                },
            )

    def get(
        self,
        submission_id: str,
        *,
        client_id: str | None,
        page: int = 1,
        page_size: int = 100,
    ) -> dict[str, Any] | None:
        where_client = " AND client_id = :client_id" if client_id else ""
        parameters: dict[str, Any] = {
            "submission_id": submission_id,
            "offset": (page - 1) * page_size,
            "page_size": page_size,
        }
        if client_id:
            parameters["client_id"] = client_id
        with self._engine.connect() as connection:
            submission_parameters = {"submission_id": submission_id}
            if client_id:
                submission_parameters["client_id"] = client_id
            row = connection.execute(
                text(
                    f"SELECT * "
                    f"FROM eairi_transaction_submissions WHERE submission_id = :submission_id"
                    f"{where_client}"
                ),
                submission_parameters,
            ).mappings().one_or_none()
            if row is None:
                return None
            item_count = connection.execute(
                text(
                    "SELECT count(*) FROM eairi_transaction_submission_items "
                    "WHERE submission_id = :submission_id"
                ),
                {"submission_id": submission_id},
            ).scalar_one()
            items = connection.execute(
                text(
                    """
                    SELECT row_number, status, errors
                    FROM eairi_transaction_submission_items
                    WHERE submission_id = :submission_id
                    ORDER BY row_number
                    OFFSET :offset LIMIT :page_size
                    """
                ),
                parameters,
            ).mappings().all()
        result = _submission_dict(row)
        result["items"] = [
            {
                "row_number": item["row_number"],
                "status": item["status"],
                "errors": item["errors"],
            }
            for item in items
        ]
        result["item_count"] = item_count
        result["items_page"] = page
        result["items_page_size"] = page_size
        return result

    def list_for_client(
        self,
        *,
        client_id: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[dict[str, Any]], int]:
        where_client = "WHERE client_id = :client_id" if client_id else ""
        parameters: dict[str, Any] = {
            "offset": (page - 1) * page_size,
            "page_size": page_size,
        }
        if client_id:
            parameters["client_id"] = client_id
        with self._engine.connect() as connection:
            total_count = connection.execute(
                text(f"SELECT count(*) FROM eairi_transaction_submissions {where_client}"),
                parameters,
            ).scalar_one()
            rows = connection.execute(
                text(
                    f"""
                    SELECT * FROM eairi_transaction_submissions {where_client}
                    ORDER BY created_at DESC, submission_id DESC
                    OFFSET :offset LIMIT :page_size
                    """
                ),
                parameters,
            ).mappings().all()
        return [_submission_dict(row) for row in rows], int(total_count)

    def close(self) -> None:
        self._engine.dispose()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _submission_dict(row: Any) -> dict[str, Any]:
    result = dict(row)
    for key in ("created_at", "processing_started_at", "completed_at"):
        value = result.get(key)
        if value is not None and value.tzinfo is None:
            result[key] = value.replace(tzinfo=timezone.utc)
    return result

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Table,
    Text,
    UniqueConstraint,
    case,
    create_engine,
    func,
    inspect,
    insert,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.engine import Connection, Engine, make_url
from sqlalchemy.exc import IntegrityError

from backend.app.models import SchemaInvalidMessage
from backend.app.schemas.investigation import (
    EvidenceDocument,
    EvidenceReference,
    InvestigationFindings,
    InvestigationResult,
    ValidatedExceptionRecord,
)
from backend.app.schemas.transaction import TransactionInput
from backend.app.schemas.validation import (
    TransactionValidationResponse,
    ValidationCode,
    ValidationException,
    ValidationSeverity,
)
from backend.app.services.investigation_retry_policy import (
    MAX_TOTAL_PROVIDER_CALLS,
)

_metadata = MetaData()
# Public metadata reference for Alembic migrations.
metadata = _metadata

_MESSAGE_DATA_COLUMN_NAMES = (
    "raw_payload",
    "uti",
    "reporting_entity",
    "counterparty_id",
    "other_counterparty_id",
    "responsible_submitting_entity",
    "instrument_type",
    "asset_class",
    "trade_timestamp",
    "settlement_date",
    "notional_amount",
    "currency",
    "direction",
    "source_system",
    "status",
    "received_ts",
)


def _message_data_columns() -> list[Column[Any]]:
    return [
        Column("raw_payload", Text, nullable=False),
        Column("uti", Text),
        Column("reporting_entity", Text),
        Column("counterparty_id", Text),
        Column("other_counterparty_id", Text),
        Column("responsible_submitting_entity", Text),
        Column("instrument_type", Text),
        Column("asset_class", Text),
        Column("trade_timestamp", Date),
        Column("settlement_date", Date),
        Column("notional_amount", Numeric),
        Column("currency", Text),
        Column("direction", Text),
        Column("source_system", Text),
        Column("status", String(10), nullable=False),
        Column("received_ts", DateTime(timezone=True), nullable=False),
    ]


_messages = Table(
    "eairi_messages",
    _metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("client_id", String(36)),
    *_message_data_columns(),
    CheckConstraint(
        "status IN ('VALID', 'INVALID')",
        name="ck_eairi_messages_status",
    ),
)

_message_errors = Table(
    "eairi_message_errors",
    _metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column(
        "message_id",
        Integer,
        ForeignKey("eairi_messages.id"),
        nullable=False,
        index=True,
    ),
    Column("exception_id", String(36), unique=True),
    Column("error_code", String(100), nullable=False),
    Column("severity", String(16), nullable=False),
    Column("field", Text),
    Column("error_description", Text, nullable=False),
    Column("created_ts", DateTime(timezone=True), nullable=False),
)

_transaction_log = Table(
    "eairi_transaction_log",
    _metadata,
    Column("id", Integer, ForeignKey("eairi_messages.id"), primary_key=True),
    *_message_data_columns(),
    Column("is_row_current", String(1), nullable=False, server_default="Y"),
    Column(
        "updated_ts",
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    ),
    CheckConstraint(
        "is_row_current IN ('Y', 'N')",
        name="ck_eairi_transaction_log_is_row_current",
    ),
)

_investigations = Table(
    "eairi_investigations",
    _metadata,
    Column("investigation_id", String(36), primary_key=True),
    Column(
        "message_error_id",
        Integer,
        ForeignKey("eairi_message_errors.id"),
        nullable=False,
        index=True,
    ),
    Column("status", String(20), nullable=False),
    Column("prompt_version", String(100), nullable=False),
    Column("likely_root_cause", Text, nullable=False),
    Column("analysis", Text, nullable=False),
    Column("confidence", Float, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

_ACTIVE_JOB_STATUS_PREDICATE = text(
    "status IN ('QUEUED', 'RUNNING', 'RETRY_WAIT')"
)

_investigation_jobs = Table(
    "eairi_investigation_jobs",
    _metadata,
    Column("job_id", String(36), primary_key=True),
    Column(
        "message_error_id",
        Integer,
        ForeignKey(
            "eairi_message_errors.id",
            name="fk_eairi_inv_job_message_error",
            ondelete="RESTRICT",
        ),
        nullable=False,
    ),
    Column("status", String(16), nullable=False, server_default=text("'QUEUED'")),
    Column("request_fingerprint", String(64), nullable=False),
    Column("prompt_version", String(100), nullable=False),
    Column("attempt_count", Integer, nullable=False, server_default=text("0")),
    Column("max_attempts", Integer, nullable=False),
    Column(
        "provider_calls_used",
        Integer,
        nullable=False,
        server_default=text("0"),
    ),
    Column(
        "max_provider_calls",
        Integer,
        nullable=False,
        server_default=text(str(MAX_TOTAL_PROVIDER_CALLS)),
    ),
    Column(
        "available_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    ),
    Column("lease_owner", String(128)),
    Column("lease_expires_at", DateTime(timezone=True)),
    Column("heartbeat_at", DateTime(timezone=True)),
    Column("fencing_token", BigInteger, nullable=False, server_default=text("0")),
    Column("started_at", DateTime(timezone=True)),
    Column("finished_at", DateTime(timezone=True)),
    Column(
        "result_investigation_id",
        String(36),
        ForeignKey(
            "eairi_investigations.investigation_id",
            name="fk_eairi_inv_job_result",
            ondelete="RESTRICT",
        ),
    ),
    Column("last_error_code", String(100)),
    Column("last_error_message", Text),
    Column(
        "created_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    ),
    Column(
        "updated_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    ),
    CheckConstraint(
        "status IN ('QUEUED', 'RUNNING', 'RETRY_WAIT', 'COMPLETED', 'FAILED')",
        name="ck_eairi_inv_job_status",
    ),
    CheckConstraint(
        "attempt_count >= 0 AND max_attempts > 0 "
        "AND attempt_count <= max_attempts",
        name="ck_eairi_inv_job_attempts",
    ),
    CheckConstraint(
        "provider_calls_used >= 0 AND max_provider_calls > 0 "
        "AND provider_calls_used <= max_provider_calls",
        name="ck_eairi_inv_job_provider_calls",
    ),
    CheckConstraint(
        f"max_provider_calls = {MAX_TOTAL_PROVIDER_CALLS}",
        name="ck_eairi_inv_job_total_provider_call_budget",
    ),
    CheckConstraint(
        "fencing_token >= 0",
        name="ck_eairi_inv_job_fencing_token",
    ),
    CheckConstraint(
        "length(request_fingerprint) = 64",
        name="ck_eairi_inv_job_fingerprint_length",
    ),
    CheckConstraint(
        """
        (
            status = 'QUEUED'
            AND attempt_count = 0
            AND provider_calls_used = 0
            AND lease_owner IS NULL
            AND lease_expires_at IS NULL
            AND heartbeat_at IS NULL
            AND finished_at IS NULL
            AND result_investigation_id IS NULL
        )
        OR
        (
            status = 'RETRY_WAIT'
            AND attempt_count > 0
            AND attempt_count < max_attempts
            AND provider_calls_used < max_provider_calls
            AND lease_owner IS NULL
            AND lease_expires_at IS NULL
            AND heartbeat_at IS NULL
            AND finished_at IS NULL
            AND result_investigation_id IS NULL
            AND last_error_code IS NOT NULL
        )
        OR
        (
            status = 'RUNNING'
            AND attempt_count > 0
            AND lease_owner IS NOT NULL
            AND lease_expires_at IS NOT NULL
            AND heartbeat_at IS NOT NULL
            AND finished_at IS NULL
            AND result_investigation_id IS NULL
        )
        OR
        (
            status = 'COMPLETED'
            AND lease_owner IS NULL
            AND lease_expires_at IS NULL
            AND heartbeat_at IS NULL
            AND finished_at IS NOT NULL
            AND result_investigation_id IS NOT NULL
        )
        OR
        (
            status = 'FAILED'
            AND lease_owner IS NULL
            AND lease_expires_at IS NULL
            AND heartbeat_at IS NULL
            AND finished_at IS NOT NULL
            AND result_investigation_id IS NULL
            AND last_error_code IS NOT NULL
        )
        """,
        name="ck_eairi_inv_job_state_shape",
    ),
    UniqueConstraint(
        "result_investigation_id",
        name="uq_eairi_inv_job_result",
    ),
)

Index(
    "uq_eairi_inv_job_one_active_per_error",
    _investigation_jobs.c.message_error_id,
    unique=True,
    postgresql_where=_ACTIVE_JOB_STATUS_PREDICATE,
)
Index(
    "ix_eairi_inv_job_claimable",
    _investigation_jobs.c.available_at,
    _investigation_jobs.c.created_at,
    _investigation_jobs.c.job_id,
    postgresql_where=text("status IN ('QUEUED', 'RETRY_WAIT')"),
)
Index(
    "ix_eairi_inv_job_expired_lease",
    _investigation_jobs.c.lease_expires_at,
    postgresql_where=text("status = 'RUNNING'"),
)
Index(
    "ix_eairi_inv_job_error_history",
    _investigation_jobs.c.message_error_id,
    _investigation_jobs.c.created_at,
    _investigation_jobs.c.job_id,
)

_investigation_job_idempotency_keys = Table(
    "eairi_investigation_job_idempotency_keys",
    _metadata,
    Column("idempotency_scope", String(128), nullable=False),
    Column("idempotency_key", String(255), nullable=False),
    Column("request_fingerprint", String(64), nullable=False),
    Column(
        "job_id",
        String(36),
        ForeignKey("eairi_investigation_jobs.job_id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column(
        "created_at",
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
    ),
    CheckConstraint(
        "length(request_fingerprint) = 64",
        name="ck_eairi_inv_job_key_fingerprint_length",
    ),
    CheckConstraint(
        "idempotency_scope = 'GLOBAL'",
        name="ck_eairi_inv_job_idempotency_scope",
    ),
    PrimaryKeyConstraint(
        "idempotency_scope",
        "idempotency_key",
        name="pk_eairi_inv_job_idempotency",
    ),
)

Index(
    "ix_eairi_inv_job_idempotency_job",
    _investigation_job_idempotency_keys.c.job_id,
)

_investigation_items = Table(
    "eairi_investigation_items",
    _metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column(
        "investigation_id",
        String(36),
        ForeignKey("eairi_investigations.investigation_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    ),
    Column("item_type", String(32), nullable=False),
    Column("position", Integer, nullable=False),
    Column("evidence_id", Text),
    Column("title", Text),
    Column("source_uri", Text),
    Column("excerpt", Text),
    Column("relevance", Text),
    Column("content", Text),
    Column("external_storage_provider", String(32)),
    Column("external_storage_id", Text),
    CheckConstraint(
        "item_type IN ('EVIDENCE', 'EVIDENCE_REFERENCE', "
        "'RECOMMENDED_ACTION', 'UNCERTAINTY')",
        name="ck_eairi_investigation_items_type",
    ),
)

_INSERT_CURRENT_TRANSACTION = text(
    "INSERT INTO eairi_transaction_current "
    f'({", ".join(_MESSAGE_DATA_COLUMN_NAMES)}, id) '
    f'SELECT {", ".join(_MESSAGE_DATA_COLUMN_NAMES)}, id '
    "FROM eairi_messages WHERE id = :message_id AND status = 'VALID'"
)

_LEGACY_TABLES = (
    "messages",
    "message_error",
    "transaction_log",
    "validated_exceptions",
    "investigations",
)

GLOBAL_IDEMPOTENCY_SCOPE = "GLOBAL"


@dataclass(frozen=True)
class InvestigationJobRecord:
    job_id: str
    message_error_id: int
    status: str
    request_fingerprint: str
    prompt_version: str
    attempt_count: int
    max_attempts: int
    provider_calls_used: int
    max_provider_calls: int
    available_at: datetime
    lease_owner: str | None
    lease_expires_at: datetime | None
    heartbeat_at: datetime | None
    fencing_token: int
    started_at: datetime | None
    finished_at: datetime | None
    result_investigation_id: str | None
    last_error_code: str | None
    last_error_message: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class InvestigationJobSubmission:
    job: InvestigationJobRecord
    reused: bool


class IdempotencyKeyReuseError(ValueError):
    pass


class InvestigationJobRequestConflictError(ValueError):
    pass


class InvestigationJobLeaseLost(RuntimeError):
    pass


class InvestigationProviderCallBudgetExhausted(RuntimeError):
    pass


class InvestigationRepository:
    def __init__(self, database_url: str) -> None:
        url = make_url(database_url)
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
        _metadata.create_all(self._engine)
        _migrate_legacy_schema(self._engine)
        _install_transaction_database_objects(self._engine)

    def save_validation_results(
        self,
        transactions: list[TransactionInput],
        results: list[TransactionValidationResponse],
        client_id: str | None = None,
    ) -> None:
        records = list(zip(transactions, results, strict=True))
        if not records:
            return

        received_at = datetime.now(timezone.utc)
        with self._engine.begin() as connection:
            for transaction, result in records:
                transaction_data = transaction.model_dump()
                message_values = {
                    **transaction_data,
                    "raw_payload": json.dumps(
                        transaction.model_dump(mode="json"),
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                    "status": result.status,
                    "received_ts": received_at,
                }
                if client_id is not None:
                    message_values["client_id"] = client_id
                message_id = connection.execute(
                    insert(_messages)
                    .values(**message_values)
                    .returning(_messages.c.id)
                ).scalar_one()

                if result.exceptions:
                    connection.execute(
                        insert(_message_errors),
                        [
                            {
                                "message_id": message_id,
                                "exception_id": exception.exception_id,
                                "error_code": exception.code.value,
                                "severity": exception.severity.value,
                                "field": exception.field,
                                "error_description": exception.message,
                                "created_ts": received_at,
                            }
                            for exception in result.exceptions
                        ],
                    )

                if result.status == "VALID":
                    connection.execute(
                        _INSERT_CURRENT_TRANSACTION,
                        {"message_id": message_id},
                    )

    def save_submission_results(
        self,
        *,
        submission_id: str,
        client_id: str,
        rows: Sequence[
            tuple[
                int,
                TransactionInput | None,
                TransactionValidationResponse | None,
                list[dict[str, str | None]],
            ]
        ],
    ) -> tuple[int, int, int]:
        """Persist validation outcomes, source-row links, and final status atomically."""
        valid_rows = 0
        invalid_rows = 0
        received_at = datetime.now(timezone.utc)
        with self._engine.begin() as connection:
            for row_number, transaction, result, structural_errors in rows:
                message_id = None
                errors = structural_errors
                if transaction is not None and result is not None:
                    transaction_data = transaction.model_dump()
                    message_values = {
                        **transaction_data,
                        "client_id": client_id,
                        "raw_payload": json.dumps(
                            transaction.model_dump(mode="json"),
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                        "status": result.status,
                        "received_ts": received_at,
                    }
                    message_id = connection.execute(
                        insert(_messages)
                        .values(**message_values)
                        .returning(_messages.c.id)
                    ).scalar_one()
                    if result.exceptions:
                        connection.execute(
                            insert(_message_errors),
                            [
                                {
                                    "message_id": message_id,
                                    "exception_id": error.exception_id,
                                    "error_code": error.code.value,
                                    "severity": error.severity.value,
                                    "field": error.field,
                                    "error_description": error.message,
                                    "created_ts": received_at,
                                }
                                for error in result.exceptions
                            ],
                        )
                    if result.status == "VALID":
                        connection.execute(
                            _INSERT_CURRENT_TRANSACTION,
                            {"message_id": message_id},
                        )
                    errors = [
                        {
                            "code": error.code.value,
                            "field": error.field,
                            "message": error.message,
                        }
                        for error in result.exceptions
                    ]
                    row_status = result.status
                else:
                    row_status = "INVALID"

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
                    {
                        "submission_id": submission_id,
                        "row_number": row_number,
                        "message_id": message_id,
                        "status": row_status,
                        "errors": json.dumps(errors),
                    },
                )
                if row_status == "VALID":
                    valid_rows += 1
                else:
                    invalid_rows += 1

            connection.execute(
                text(
                    """
                    UPDATE eairi_transaction_submissions
                    SET status = 'COMPLETED', total_rows = :total_rows,
                        valid_rows = :valid_rows, invalid_rows = :invalid_rows,
                        completed_at = :now, error_message = NULL
                    WHERE submission_id = :submission_id
                      AND client_id = :client_id
                    """
                ),
                {
                    "submission_id": submission_id,
                    "client_id": client_id,
                    "total_rows": len(rows),
                    "valid_rows": valid_rows,
                    "invalid_rows": invalid_rows,
                    "now": received_at,
                },
            )
        return len(rows), valid_rows, invalid_rows

    def save_schema_invalid_messages(
        self,
        messages: Sequence[SchemaInvalidMessage],
        client_id: str | None = None,
    ) -> None:
        if not messages:
            return
        received_at = datetime.now(timezone.utc)
        with self._engine.begin() as connection:
            for message in messages:
                message_values = {
                    "raw_payload": message.raw_payload,
                    "status": "INVALID",
                    "received_ts": received_at,
                }
                if client_id is not None:
                    message_values["client_id"] = client_id
                message_id = connection.execute(
                    insert(_messages)
                    .values(**message_values)
                    .returning(_messages.c.id)
                ).scalar_one()
                connection.execute(
                    insert(_message_errors),
                    [
                        {
                            "message_id": message_id,
                            "exception_id": None,
                            "created_ts": received_at,
                            "error_code": issue.code,
                            "severity": issue.severity,
                            "field": issue.field,
                            "error_description": issue.description,
                        }
                        for issue in message.errors
                    ],
                )

    def save_exceptions(
        self,
        records: list[tuple[ValidationException, TransactionInput]],
    ) -> None:
        grouped_records: dict[
            str, tuple[TransactionInput, list[ValidationException]]
        ] = {}
        for exception, transaction in records:
            transaction_key = json.dumps(
                transaction.model_dump(mode="json"),
                ensure_ascii=False,
                sort_keys=True,
            )
            if transaction_key not in grouped_records:
                grouped_records[transaction_key] = (transaction, [])
            grouped_records[transaction_key][1].append(exception)

        transactions: list[TransactionInput] = []
        results: list[TransactionValidationResponse] = []
        for transaction, exceptions in grouped_records.values():
            transactions.append(transaction)
            results.append(
                TransactionValidationResponse(
                    uti=transaction.uti,
                    status="INVALID",
                    message=f"Transaction has {len(exceptions)} validation exception(s).",
                    exceptions=exceptions,
                )
            )
        self.save_validation_results(transactions, results)

    def save_exception(
        self,
        exception: ValidationException,
        transaction: TransactionInput,
    ) -> None:
        self.save_exceptions([(exception, transaction)])

    def get_exception(
        self, exception_id: str, *, client_id: str | None = None
    ) -> ValidatedExceptionRecord | None:
        transaction_columns = [
            _messages.c[name].label(f"transaction_{name}")
            for name in (
                "uti",
                "reporting_entity",
                "counterparty_id",
                "other_counterparty_id",
                "responsible_submitting_entity",
                "instrument_type",
                "asset_class",
                "trade_timestamp",
                "settlement_date",
                "notional_amount",
                "currency",
                "direction",
                "source_system",
            )
        ]
        statement = (
            select(
                _message_errors.c.exception_id,
                _message_errors.c.error_code,
                _message_errors.c.severity,
                _message_errors.c.field,
                _message_errors.c.error_description,
                _message_errors.c.created_ts,
                *transaction_columns,
            )
            .join(_messages, _messages.c.id == _message_errors.c.message_id)
            .where(_message_errors.c.exception_id == exception_id)
        )
        if client_id is not None:
            statement = statement.where(_messages.c.client_id == client_id)
        with self._engine.connect() as connection:
            row = connection.execute(statement).mappings().one_or_none()

        if row is None:
            return None

        exception = ValidationException(
            exception_id=row["exception_id"],
            code=ValidationCode(row["error_code"]),
            severity=ValidationSeverity(row["severity"]),
            field=row["field"],
            message=row["error_description"],
        )
        transaction = TransactionInput.model_validate(
            {
                name: row[f"transaction_{name}"]
                for name in (
                    "uti",
                    "reporting_entity",
                    "counterparty_id",
                    "other_counterparty_id",
                    "responsible_submitting_entity",
                    "instrument_type",
                    "asset_class",
                    "trade_timestamp",
                    "settlement_date",
                    "notional_amount",
                    "currency",
                    "direction",
                    "source_system",
                )
            }
        )
        return ValidatedExceptionRecord(
            exception=exception,
            transaction=transaction,
            created_at=_utc_datetime(row["created_ts"]),
        )

    def list_exceptions(
        self,
        *,
        page: int,
        page_size: int,
        error_code: str | None = None,
        severity: str | None = None,
        investigation_status: str | None = None,
        client_id: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        ranked_investigations = (
            select(
                _investigations.c.message_error_id,
                _investigations.c.investigation_id,
                _investigations.c.status,
                func.row_number()
                .over(
                    partition_by=_investigations.c.message_error_id,
                    order_by=(
                        _investigations.c.created_at.desc(),
                        _investigations.c.investigation_id.desc(),
                    ),
                )
                .label("investigation_rank"),
            )
            .subquery()
        )
        latest_investigation = (
            select(
                ranked_investigations.c.message_error_id,
                ranked_investigations.c.investigation_id,
                ranked_investigations.c.status,
            )
            .where(ranked_investigations.c.investigation_rank == 1)
            .subquery()
        )
        from_clause = (
            _message_errors.join(
                _messages,
                _messages.c.id == _message_errors.c.message_id,
            )
            .outerjoin(
                latest_investigation,
                latest_investigation.c.message_error_id == _message_errors.c.id,
            )
        )
        persisted_status = case(
            (
                latest_investigation.c.investigation_id.is_(None),
                "NOT_RECORDED",
            ),
            else_=latest_investigation.c.status,
        )
        filters = []
        if client_id is not None:
            filters.append(_messages.c.client_id == client_id)
        if error_code is not None:
            filters.append(_message_errors.c.error_code == error_code)
        if severity is not None:
            filters.append(_message_errors.c.severity == severity)
        if investigation_status == "NOT_RECORDED":
            filters.append(latest_investigation.c.investigation_id.is_(None))
        elif investigation_status is not None:
            filters.append(latest_investigation.c.status == investigation_status)

        count_statement = (
            select(func.count(_message_errors.c.id))
            .select_from(from_clause)
            .where(*filters)
        )
        rows_statement = (
            select(
                _message_errors.c.id.label("message_error_id"),
                _message_errors.c.message_id,
                _message_errors.c.exception_id,
                _message_errors.c.error_code,
                _message_errors.c.severity,
                _message_errors.c.field,
                _message_errors.c.error_description.label("description"),
                _message_errors.c.created_ts.label("created_at"),
                _messages.c.uti,
                latest_investigation.c.investigation_id,
                persisted_status.label("investigation_status"),
            )
            .select_from(from_clause)
            .where(*filters)
            .order_by(
                _message_errors.c.created_ts.desc(),
                _message_errors.c.id.desc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )

        with self._engine.connect() as connection:
            total_count = connection.execute(count_statement).scalar_one()
            rows = connection.execute(rows_statement).mappings().all()

        return [dict(row) for row in rows], total_count

    def save_investigation(self, result: InvestigationResult) -> None:
        with self._engine.begin() as connection:
            message_error_id = connection.execute(
                select(_message_errors.c.id).where(
                    _message_errors.c.exception_id == result.exception_id
                )
            ).scalar_one_or_none()
            if message_error_id is None:
                raise ValueError(
                    "Investigation result references an unknown validation exception."
                )
            _insert_investigation_result(connection, result, message_error_id)

    @staticmethod
    def fingerprint_investigation_job_request(
        message_error_id: int,
        request_options: Mapping[str, Any] | None = None,
    ) -> str:
        if message_error_id < 1:
            raise ValueError("message_error_id must be greater than zero.")
        fingerprint_payload = {
            "operation": "investigation-jobs-v1",
            "message_error_id": message_error_id,
            "options": dict(request_options or {}),
        }
        canonical_payload = json.dumps(
            fingerprint_payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        return hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()

    def submit_investigation_job(
        self,
        message_error_id: int,
        idempotency_key: str,
        prompt_version: str,
        max_attempts: int,
        request_options: Mapping[str, Any] | None = None,
    ) -> InvestigationJobSubmission:
        self._require_postgresql("Investigation job submission")
        if not idempotency_key or len(idempotency_key) > 255:
            raise ValueError("idempotency_key must contain 1 to 255 characters.")
        if not prompt_version or len(prompt_version) > 100:
            raise ValueError("prompt_version must contain 1 to 100 characters.")
        if max_attempts < 1:
            raise ValueError("max_attempts must be positive.")

        request_fingerprint = self.fingerprint_investigation_job_request(
            message_error_id,
            request_options,
        )
        try:
            with self._engine.begin() as connection:
                exception_row = connection.execute(
                    select(_message_errors.c.id)
                    .where(_message_errors.c.id == message_error_id)
                    .with_for_update()
                ).scalar_one_or_none()
                if exception_row is None:
                    raise LookupError(
                        f"Unknown message_error_id: {message_error_id}"
                    )

                key_row = self._get_idempotency_mapping(
                    connection,
                    GLOBAL_IDEMPOTENCY_SCOPE,
                    idempotency_key,
                )
                if key_row is not None:
                    if key_row["request_fingerprint"] != request_fingerprint:
                        raise IdempotencyKeyReuseError(
                            "Idempotency key was already used for a different "
                            "request."
                        )
                    job_row = self._get_job_row(connection, key_row["job_id"])
                    if job_row is None:
                        raise RuntimeError(
                            "Idempotency mapping references a missing job."
                        )
                    return InvestigationJobSubmission(
                        job=_investigation_job_from_row(job_row),
                        reused=True,
                    )

                active_row = self._get_active_job_row(
                    connection,
                    message_error_id,
                )
                if active_row is not None:
                    if active_row["request_fingerprint"] != request_fingerprint:
                        raise InvestigationJobRequestConflictError(
                            "An active job exists for a different request."
                        )
                    self._insert_idempotency_mapping(
                        connection,
                        idempotency_key,
                        request_fingerprint,
                        active_row["job_id"],
                    )
                    return InvestigationJobSubmission(
                        job=_investigation_job_from_row(active_row),
                        reused=True,
                    )

                candidate_job_id = str(uuid4())
                inserted_job_id = connection.execute(
                    postgresql_insert(_investigation_jobs)
                    .values(
                        job_id=candidate_job_id,
                        message_error_id=message_error_id,
                        status="QUEUED",
                        request_fingerprint=request_fingerprint,
                        prompt_version=prompt_version,
                        attempt_count=0,
                        max_attempts=max_attempts,
                        provider_calls_used=0,
                        max_provider_calls=MAX_TOTAL_PROVIDER_CALLS,
                        available_at=func.clock_timestamp(),
                    )
                    .on_conflict_do_nothing(
                        index_elements=[_investigation_jobs.c.message_error_id],
                        index_where=_ACTIVE_JOB_STATUS_PREDICATE,
                    )
                    .returning(_investigation_jobs.c.job_id)
                ).scalar_one_or_none()

                if inserted_job_id is None:
                    active_row = self._get_active_job_row(
                        connection,
                        message_error_id,
                    )
                    if active_row is None:
                        raise RuntimeError(
                            "An active-job conflict occurred without a winning row."
                        )
                    if active_row["request_fingerprint"] != request_fingerprint:
                        raise InvestigationJobRequestConflictError(
                            "An active job exists for a different request."
                        )
                    winning_job_id = active_row["job_id"]
                else:
                    winning_job_id = inserted_job_id

                self._insert_idempotency_mapping(
                    connection,
                    idempotency_key,
                    request_fingerprint,
                    winning_job_id,
                )
                winning_row = self._get_job_row(connection, winning_job_id)
                if winning_row is None:
                    raise RuntimeError("The submitted job could not be reloaded.")
                return InvestigationJobSubmission(
                    job=_investigation_job_from_row(winning_row),
                    reused=inserted_job_id is None,
                )
        except IntegrityError:
            # A key may race with a request for a different exception row. The
            # uniqueness constraint selects one transaction; the loser rereads it.
            with self._engine.connect() as connection:
                key_row = self._get_idempotency_mapping(
                    connection,
                    GLOBAL_IDEMPOTENCY_SCOPE,
                    idempotency_key,
                )
                if key_row is None:
                    raise
                if key_row["request_fingerprint"] != request_fingerprint:
                    raise IdempotencyKeyReuseError(
                        "Idempotency key was already used for a different request."
                    )
                job_row = self._get_job_row(connection, key_row["job_id"])
                if job_row is None:
                    raise RuntimeError(
                        "Idempotency mapping references a missing job."
                    )
                return InvestigationJobSubmission(
                    job=_investigation_job_from_row(job_row),
                    reused=True,
                )

    def get_investigation_job(
        self,
        job_id: str,
    ) -> InvestigationJobRecord | None:
        with self._engine.connect() as connection:
            row = self._get_job_row(connection, job_id)
        return _investigation_job_from_row(row) if row is not None else None

    def claim_investigation_jobs(
        self,
        worker_id: str,
        batch_size: int,
        lease_seconds: int,
    ) -> list[InvestigationJobRecord]:
        self._require_postgresql("Investigation job claiming")
        if not worker_id or len(worker_id) > 128:
            raise ValueError("worker_id must contain 1 to 128 characters.")
        if batch_size < 1 or lease_seconds < 1:
            raise ValueError("batch_size and lease_seconds must be positive.")

        claim_statement = text(
            """
            WITH picked AS (
                SELECT job_id
                FROM eairi_investigation_jobs
                WHERE status IN ('QUEUED', 'RETRY_WAIT')
                  AND available_at <= clock_timestamp()
                  AND attempt_count < max_attempts
                  AND provider_calls_used < max_provider_calls
                ORDER BY available_at, created_at, job_id
                FOR UPDATE SKIP LOCKED
                LIMIT :batch_size
            )
            UPDATE eairi_investigation_jobs AS job
            SET status = 'RUNNING',
                attempt_count = job.attempt_count + 1,
                lease_owner = :worker_id,
                lease_expires_at =
                    clock_timestamp() + (:lease_seconds * INTERVAL '1 second'),
                heartbeat_at = clock_timestamp(),
                fencing_token = job.fencing_token + 1,
                started_at = COALESCE(job.started_at, clock_timestamp()),
                updated_at = clock_timestamp()
            FROM picked
            WHERE job.job_id = picked.job_id
            RETURNING job.*
            """
        )
        with self._engine.begin() as connection:
            rows = connection.execute(
                claim_statement,
                {
                    "batch_size": batch_size,
                    "worker_id": worker_id,
                    "lease_seconds": lease_seconds,
                },
            ).mappings().all()
        return [_investigation_job_from_row(row) for row in rows]

    def heartbeat_investigation_job(
        self,
        job_id: str,
        worker_id: str,
        fencing_token: int,
        lease_seconds: int,
    ) -> bool:
        self._require_postgresql("Investigation job heartbeats")
        if lease_seconds < 1:
            raise ValueError("lease_seconds must be positive.")
        heartbeat_statement = text(
            """
            UPDATE eairi_investigation_jobs
            SET lease_expires_at =
                    clock_timestamp() + (:lease_seconds * INTERVAL '1 second'),
                heartbeat_at = clock_timestamp(),
                updated_at = clock_timestamp()
            WHERE job_id = :job_id
              AND status = 'RUNNING'
              AND lease_owner = :worker_id
              AND fencing_token = :fencing_token
              AND lease_expires_at > clock_timestamp()
            """
        )
        with self._engine.begin() as connection:
            result = connection.execute(
                heartbeat_statement,
                {
                    "job_id": job_id,
                    "worker_id": worker_id,
                    "fencing_token": fencing_token,
                    "lease_seconds": lease_seconds,
                },
            )
        return result.rowcount == 1

    def reserve_investigation_provider_call(
        self,
        job_id: str,
        worker_id: str,
        fencing_token: int,
    ) -> int:
        self._require_postgresql("Investigation provider-call reservation")
        with self._engine.begin() as connection:
            row = connection.execute(
                select(_investigation_jobs)
                .where(
                    _investigation_jobs.c.job_id == job_id,
                    _investigation_jobs.c.status == "RUNNING",
                    _investigation_jobs.c.lease_owner == worker_id,
                    _investigation_jobs.c.fencing_token == fencing_token,
                    _investigation_jobs.c.lease_expires_at
                    > func.clock_timestamp(),
                )
                .with_for_update()
            ).mappings().one_or_none()
            if row is None:
                raise InvestigationJobLeaseLost(
                    "The worker no longer owns a valid investigation job lease."
                )
            if row["provider_calls_used"] >= row["max_provider_calls"]:
                raise InvestigationProviderCallBudgetExhausted(
                    "The investigation job exhausted its provider-call budget."
                )
            updated_count = connection.execute(
                update(_investigation_jobs)
                .where(
                    _investigation_jobs.c.job_id == job_id,
                    _investigation_jobs.c.status == "RUNNING",
                    _investigation_jobs.c.lease_owner == worker_id,
                    _investigation_jobs.c.fencing_token == fencing_token,
                    _investigation_jobs.c.lease_expires_at
                    > func.clock_timestamp(),
                    _investigation_jobs.c.provider_calls_used
                    < _investigation_jobs.c.max_provider_calls,
                )
                .values(
                    provider_calls_used=(
                        _investigation_jobs.c.provider_calls_used + 1
                    ),
                    updated_at=func.clock_timestamp(),
                )
            ).rowcount
            if updated_count != 1:
                raise InvestigationJobLeaseLost(
                    "The worker lost its lease before reserving a provider call."
                )
            return row["provider_calls_used"] + 1

    def retry_or_fail_investigation_job(
        self,
        job_id: str,
        worker_id: str,
        fencing_token: int,
        error_code: str,
        error_message: str,
        retryable: bool,
        retry_delay_seconds: int,
    ) -> InvestigationJobRecord:
        self._require_postgresql("Investigation job failure handling")
        if not error_code or len(error_code) > 100:
            raise ValueError("error_code must contain 1 to 100 characters.")
        if retry_delay_seconds < 0:
            raise ValueError("retry_delay_seconds cannot be negative.")
        with self._engine.begin() as connection:
            row = self._get_leased_job_row(
                connection,
                job_id,
                worker_id,
                fencing_token,
            )
            if row is None:
                raise InvestigationJobLeaseLost(
                    "The worker no longer owns a valid investigation job lease."
                )
            should_retry = (
                retryable
                and row["attempt_count"] < row["max_attempts"]
                and row["provider_calls_used"] < row["max_provider_calls"]
            )
            target_status = "RETRY_WAIT" if should_retry else "FAILED"
            updated_values: dict[str, Any] = {
                "status": target_status,
                "finished_at": None if should_retry else func.clock_timestamp(),
                "lease_owner": None,
                "lease_expires_at": None,
                "heartbeat_at": None,
                "last_error_code": error_code,
                "last_error_message": error_message[:2048],
                "updated_at": func.clock_timestamp(),
            }
            update_parameters: dict[str, Any] = {}
            if should_retry:
                updated_values["available_at"] = text(
                    "clock_timestamp() + "
                    "(:retry_delay_seconds * INTERVAL '1 second')"
                )
                update_parameters["retry_delay_seconds"] = retry_delay_seconds
            updated = connection.execute(
                update(_investigation_jobs)
                .where(
                    _investigation_jobs.c.job_id == job_id,
                    _investigation_jobs.c.status == "RUNNING",
                    _investigation_jobs.c.lease_owner == worker_id,
                    _investigation_jobs.c.fencing_token == fencing_token,
                    _investigation_jobs.c.lease_expires_at
                    > func.clock_timestamp(),
                )
                .values(**updated_values),
                update_parameters,
            )
            if updated.rowcount != 1:
                raise InvestigationJobLeaseLost(
                    "The worker lost its lease before recording the failure."
                )
            updated_row = self._get_job_row(connection, job_id)
            if updated_row is None:
                raise RuntimeError("The updated investigation job disappeared.")
            return _investigation_job_from_row(updated_row)

    def recover_expired_investigation_jobs(
        self,
        retry_delay_seconds: int,
        batch_size: int = 100,
    ) -> list[InvestigationJobRecord]:
        self._require_postgresql("Investigation job lease recovery")
        if retry_delay_seconds < 0 or batch_size < 1:
            raise ValueError("Retry delay must be non-negative and batch size positive.")
        with self._engine.begin() as connection:
            expired_rows = connection.execute(
                select(_investigation_jobs)
                .where(
                    _investigation_jobs.c.status == "RUNNING",
                    _investigation_jobs.c.lease_expires_at
                    <= func.clock_timestamp(),
                )
                .order_by(_investigation_jobs.c.lease_expires_at)
                .limit(batch_size)
                .with_for_update(skip_locked=True)
            ).mappings().all()
            recovered_rows: list[InvestigationJobRecord] = []
            for row in expired_rows:
                should_retry = (
                    row["attempt_count"] < row["max_attempts"]
                    and row["provider_calls_used"] < row["max_provider_calls"]
                )
                target_status = "RETRY_WAIT" if should_retry else "FAILED"
                recovered_values: dict[str, Any] = {
                    "status": target_status,
                    "finished_at": (
                        None if should_retry else func.clock_timestamp()
                    ),
                    "lease_owner": None,
                    "lease_expires_at": None,
                    "heartbeat_at": None,
                    "last_error_code": "WORKER_LEASE_EXPIRED",
                    "last_error_message": (
                        "Worker lease expired before job completion."
                    ),
                    "updated_at": func.clock_timestamp(),
                }
                recovery_parameters: dict[str, Any] = {}
                if should_retry:
                    recovered_values["available_at"] = text(
                        "clock_timestamp() + "
                        "(:retry_delay_seconds * INTERVAL '1 second')"
                    )
                    recovery_parameters["retry_delay_seconds"] = (
                        retry_delay_seconds
                    )
                connection.execute(
                    update(_investigation_jobs)
                    .where(
                        _investigation_jobs.c.job_id == row["job_id"],
                        _investigation_jobs.c.status == "RUNNING",
                        _investigation_jobs.c.fencing_token
                        == row["fencing_token"],
                        _investigation_jobs.c.lease_expires_at
                        <= func.clock_timestamp(),
                    )
                    .values(**recovered_values),
                    recovery_parameters,
                )
                updated_row = self._get_job_row(connection, row["job_id"])
                if updated_row is None:
                    raise RuntimeError(
                        "A recovered investigation job could not be reloaded."
                    )
                recovered_rows.append(_investigation_job_from_row(updated_row))
        return recovered_rows

    def complete_investigation_job(
        self,
        job_id: str,
        worker_id: str,
        fencing_token: int,
        result: InvestigationResult,
    ) -> InvestigationJobRecord:
        self._require_postgresql("Investigation job completion")
        with self._engine.begin() as connection:
            job_row = self._get_leased_job_row(
                connection,
                job_id,
                worker_id,
                fencing_token,
            )
            if job_row is None:
                raise InvestigationJobLeaseLost(
                    "The worker no longer owns a valid investigation job lease."
                )
            exception_id = connection.execute(
                select(_message_errors.c.exception_id).where(
                    _message_errors.c.id == job_row["message_error_id"]
                )
            ).scalar_one_or_none()
            if exception_id is None or exception_id != result.exception_id:
                raise ValueError(
                    "Investigation result does not match the job's exception."
                )
            if result.prompt_version != job_row["prompt_version"]:
                raise ValueError(
                    "Investigation result prompt version does not match the job."
                )

            _insert_investigation_result(
                connection,
                result,
                job_row["message_error_id"],
            )
            completed = connection.execute(
                update(_investigation_jobs)
                .where(
                    _investigation_jobs.c.job_id == job_id,
                    _investigation_jobs.c.status == "RUNNING",
                    _investigation_jobs.c.lease_owner == worker_id,
                    _investigation_jobs.c.fencing_token == fencing_token,
                    _investigation_jobs.c.lease_expires_at
                    > func.clock_timestamp(),
                )
                .values(
                    status="COMPLETED",
                    result_investigation_id=result.investigation_id,
                    finished_at=func.clock_timestamp(),
                    lease_owner=None,
                    lease_expires_at=None,
                    heartbeat_at=None,
                    updated_at=func.clock_timestamp(),
                )
            )
            if completed.rowcount != 1:
                raise InvestigationJobLeaseLost(
                    "The worker lost its lease before committing the result."
                )
            completed_row = self._get_job_row(connection, job_id)
            if completed_row is None:
                raise RuntimeError("The completed investigation job disappeared.")
            return _investigation_job_from_row(completed_row)

    def _require_postgresql(self, operation: str) -> None:
        if self._engine.dialect.name != "postgresql":
            raise RuntimeError(f"{operation} requires PostgreSQL.")

    @staticmethod
    def _get_idempotency_mapping(
        connection: Connection,
        scope: str,
        idempotency_key: str,
    ) -> Mapping[str, Any] | None:
        return (
            connection.execute(
                select(_investigation_job_idempotency_keys).where(
                    _investigation_job_idempotency_keys.c.idempotency_scope
                    == scope,
                    _investigation_job_idempotency_keys.c.idempotency_key
                    == idempotency_key,
                )
            )
            .mappings()
            .one_or_none()
        )

    @staticmethod
    def _get_active_job_row(
        connection: Connection,
        message_error_id: int,
    ) -> Mapping[str, Any] | None:
        return (
            connection.execute(
                select(_investigation_jobs)
                .where(
                    _investigation_jobs.c.message_error_id == message_error_id,
                    _investigation_jobs.c.status.in_(
                        ("QUEUED", "RUNNING", "RETRY_WAIT")
                    ),
                )
                .order_by(
                    _investigation_jobs.c.created_at.desc(),
                    _investigation_jobs.c.job_id.desc(),
                )
                .limit(1)
            )
            .mappings()
            .one_or_none()
        )

    @staticmethod
    def _get_job_row(
        connection: Connection,
        job_id: str,
    ) -> Mapping[str, Any] | None:
        return (
            connection.execute(
                select(_investigation_jobs).where(
                    _investigation_jobs.c.job_id == job_id
                )
            )
            .mappings()
            .one_or_none()
        )

    @staticmethod
    def _get_leased_job_row(
        connection: Connection,
        job_id: str,
        worker_id: str,
        fencing_token: int,
    ) -> Mapping[str, Any] | None:
        return (
            connection.execute(
                select(_investigation_jobs)
                .where(
                    _investigation_jobs.c.job_id == job_id,
                    _investigation_jobs.c.status == "RUNNING",
                    _investigation_jobs.c.lease_owner == worker_id,
                    _investigation_jobs.c.fencing_token == fencing_token,
                    _investigation_jobs.c.lease_expires_at
                    > func.clock_timestamp(),
                )
                .with_for_update()
            )
            .mappings()
            .one_or_none()
        )

    @staticmethod
    def _insert_idempotency_mapping(
        connection: Connection,
        idempotency_key: str,
        request_fingerprint: str,
        job_id: str,
    ) -> None:
        connection.execute(
            insert(_investigation_job_idempotency_keys).values(
                idempotency_scope=GLOBAL_IDEMPOTENCY_SCOPE,
                idempotency_key=idempotency_key,
                request_fingerprint=request_fingerprint,
                job_id=job_id,
            )
        )

    def get_investigation(
        self, investigation_id: str, *, client_id: str | None = None
    ) -> InvestigationResult | None:
        with self._engine.connect() as connection:
            statement = select(_investigations).where(
                _investigations.c.investigation_id == investigation_id
            )
            if client_id is not None:
                statement = statement.where(
                    _investigations.c.message_error_id.in_(
                        select(_message_errors.c.id)
                        .join(
                            _messages,
                            _messages.c.id == _message_errors.c.message_id,
                        )
                        .where(_messages.c.client_id == client_id)
                    )
                )
            header = connection.execute(statement).mappings().one_or_none()
            if header is None:
                return None
            items = connection.execute(
                select(_investigation_items)
                .where(
                    _investigation_items.c.investigation_id == investigation_id
                )
                .order_by(_investigation_items.c.position, _investigation_items.c.id)
            ).mappings().all()

        evidence = [
            EvidenceDocument(
                evidence_id=item["evidence_id"],
                title=item["title"],
                source_uri=item["source_uri"],
                excerpt=item["excerpt"],
            )
            for item in items
            if item["item_type"] == "EVIDENCE"
        ]
        evidence_references = [
            EvidenceReference(
                evidence_id=item["evidence_id"],
                relevance=item["relevance"],
            )
            for item in items
            if item["item_type"] == "EVIDENCE_REFERENCE"
        ]
        recommended_actions = [
            item["content"]
            for item in items
            if item["item_type"] == "RECOMMENDED_ACTION"
        ]
        uncertainties = [
            item["content"]
            for item in items
            if item["item_type"] == "UNCERTAINTY"
        ]
        return InvestigationResult(
            investigation_id=header["investigation_id"],
            exception_id=self._get_exception_id(header["message_error_id"]),
            status=header["status"],
            prompt_version=header["prompt_version"],
            findings=InvestigationFindings(
                likely_root_cause=header["likely_root_cause"],
                analysis=header["analysis"],
                confidence=header["confidence"],
                evidence_references=evidence_references,
                recommended_actions=recommended_actions,
                uncertainties=uncertainties,
            ),
            evidence=evidence,
            created_at=_utc_datetime(header["created_at"]),
        )

    def _get_exception_id(self, message_error_id: int) -> str:
        with self._engine.connect() as connection:
            exception_id = connection.execute(
                select(_message_errors.c.exception_id).where(
                    _message_errors.c.id == message_error_id
                )
            ).scalar_one()
        if exception_id is None:
            raise ValueError("Investigation row has no linked validation exception.")
        return exception_id

    def close(self) -> None:
        self._engine.dispose()


def _insert_investigation_result(
    connection: Connection,
    result: InvestigationResult,
    message_error_id: int,
) -> None:
    connection.execute(
        insert(_investigations).values(
            investigation_id=result.investigation_id,
            message_error_id=message_error_id,
            status=result.status,
            prompt_version=result.prompt_version,
            likely_root_cause=result.findings.likely_root_cause,
            analysis=result.findings.analysis,
            confidence=result.findings.confidence,
            created_at=result.created_at,
        )
    )
    item_values: list[dict[str, Any]] = []
    item_values.extend(
        {
            "investigation_id": result.investigation_id,
            "item_type": "EVIDENCE",
            "position": position,
            "evidence_id": document.evidence_id,
            "title": document.title,
            "source_uri": document.source_uri,
            "excerpt": document.excerpt,
        }
        for position, document in enumerate(result.evidence)
    )
    item_values.extend(
        {
            "investigation_id": result.investigation_id,
            "item_type": "EVIDENCE_REFERENCE",
            "position": position,
            "evidence_id": reference.evidence_id,
            "relevance": reference.relevance,
        }
        for position, reference in enumerate(result.findings.evidence_references)
    )
    item_values.extend(
        {
            "investigation_id": result.investigation_id,
            "item_type": "RECOMMENDED_ACTION",
            "position": position,
            "content": action,
        }
        for position, action in enumerate(result.findings.recommended_actions)
    )
    item_values.extend(
        {
            "investigation_id": result.investigation_id,
            "item_type": "UNCERTAINTY",
            "position": position,
            "content": uncertainty,
        }
        for position, uncertainty in enumerate(result.findings.uncertainties)
    )
    if item_values:
        for item in item_values:
            for column_name in (
                "evidence_id",
                "title",
                "source_uri",
                "excerpt",
                "relevance",
                "content",
                "external_storage_provider",
                "external_storage_id",
            ):
                item.setdefault(column_name, None)
        connection.execute(insert(_investigation_items), item_values)


def _investigation_job_from_row(
    row: Mapping[str, Any],
) -> InvestigationJobRecord:
    return InvestigationJobRecord(
        job_id=row["job_id"],
        message_error_id=row["message_error_id"],
        status=row["status"],
        request_fingerprint=row["request_fingerprint"],
        prompt_version=row["prompt_version"],
        attempt_count=row["attempt_count"],
        max_attempts=row["max_attempts"],
        provider_calls_used=row["provider_calls_used"],
        max_provider_calls=row["max_provider_calls"],
        available_at=row["available_at"],
        lease_owner=row["lease_owner"],
        lease_expires_at=row["lease_expires_at"],
        heartbeat_at=row["heartbeat_at"],
        fencing_token=row["fencing_token"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        result_investigation_id=row["result_investigation_id"],
        last_error_code=row["last_error_code"],
        last_error_message=row["last_error_message"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _migrate_legacy_schema(engine: Engine) -> None:
    inspector = inspect(engine)
    legacy_tables = set(inspector.get_table_names()).intersection(_LEGACY_TABLES)
    if not legacy_tables:
        return

    expected_columns = {
        "messages": {"id", *_MESSAGE_DATA_COLUMN_NAMES},
        "message_error": {
            "id",
            "message_id",
            "error_code",
            "error_description",
        },
        "transaction_log": {
            "id",
            *_MESSAGE_DATA_COLUMN_NAMES,
            "is_row_current",
            "updated_ts",
        },
        "validated_exceptions": {
            "exception_id",
            "exception_payload",
            "transaction_payload",
            "created_at",
        },
        "investigations": {
            "investigation_id",
            "exception_id",
            "result_payload",
            "created_at",
        },
    }
    for table_name in legacy_tables:
        actual_columns = {
            column["name"] for column in inspector.get_columns(table_name)
        }
        if not expected_columns[table_name].issubset(actual_columns):
            raise RuntimeError(
                f"Legacy table {table_name!r} has an unexpected schema; "
                "automatic consolidation was stopped to protect its data."
            )

    legacy_metadata = MetaData()
    legacy = {
        name: Table(name, legacy_metadata, autoload_with=engine)
        for name in legacy_tables
    }
    with engine.begin() as connection:
        target_tables = (
            _messages,
            _message_errors,
            _transaction_log,
            _investigations,
            _investigation_items,
        )
        if any(
            connection.execute(
                text(f"SELECT COUNT(*) FROM {table.name}")
            ).scalar_one()
            for table in target_tables
        ):
            raise RuntimeError(
                "Both legacy and namespaced audit tables contain data. "
                "Automatic consolidation stopped to avoid duplicating records."
            )

        message_rows: dict[int, Mapping[str, Any]] = {}
        if "messages" in legacy:
            rows = connection.execute(select(legacy["messages"])).mappings().all()
            for row in rows:
                values = {name: row[name] for name in _MESSAGE_DATA_COLUMN_NAMES}
                values["id"] = row["id"]
                connection.execute(insert(_messages).values(**values))
                message_rows[row["id"]] = dict(row)

        legacy_error_rows: list[dict[str, Any]] = []
        if "message_error" in legacy:
            rows = connection.execute(
                select(legacy["message_error"])
            ).mappings().all()
            for row in rows:
                error_values = {
                    "id": row["id"],
                    "message_id": row["message_id"],
                    "exception_id": None,
                    "error_code": row["error_code"],
                    "severity": ValidationSeverity.ERROR.value,
                    "field": None,
                    "error_description": row["error_description"],
                    "created_ts": message_rows[row["message_id"]].get("received_ts")
                    or datetime.now(timezone.utc),
                }
                connection.execute(
                    insert(_message_errors).values(**error_values)
                )
                legacy_error_rows.append(error_values)

        if "transaction_log" in legacy:
            rows = connection.execute(
                select(legacy["transaction_log"])
            ).mappings().all()
            for row in rows:
                values = {
                    name: row[name]
                    for name in (
                        "id",
                        *_MESSAGE_DATA_COLUMN_NAMES,
                        "is_row_current",
                        "updated_ts",
                    )
                }
                connection.execute(insert(_transaction_log).values(**values))

        used_legacy_error_ids: set[int] = set()
        exception_message_ids: dict[str, int] = {}
        if "validated_exceptions" in legacy:
            rows = connection.execute(
                select(legacy["validated_exceptions"])
            ).mappings().all()
            for row in rows:
                exception_payload = _decode_json_mapping(
                    row["exception_payload"], "exception_payload"
                )
                transaction_payload = _decode_json_mapping(
                    row["transaction_payload"], "transaction_payload"
                )
                exception = ValidationException.model_validate(exception_payload)
                transaction = TransactionInput.model_validate(transaction_payload)
                message_id = _find_legacy_message_id(
                    transaction,
                    message_rows,
                )
                if message_id is None:
                    received_at = row["created_at"] or datetime.now(timezone.utc)
                    values = {
                        **transaction.model_dump(),
                        "raw_payload": json.dumps(
                            transaction.model_dump(mode="json"),
                            ensure_ascii=False,
                            separators=(",", ":"),
                        ),
                        "status": "INVALID",
                        "received_ts": received_at,
                    }
                    message_id = connection.execute(
                        insert(_messages)
                        .values(**values)
                        .returning(_messages.c.id)
                    ).scalar_one()
                    message_rows[message_id] = values

                exception_message_ids[exception.exception_id] = message_id
                matching_error = next(
                    (
                        error_row
                        for error_row in legacy_error_rows
                        if error_row["id"] not in used_legacy_error_ids
                        and error_row["message_id"] == message_id
                        and error_row["error_code"] == exception.code.value
                        and error_row["error_description"] == exception.message
                    ),
                    None,
                )
                error_values = {
                    "message_id": message_id,
                    "exception_id": exception.exception_id,
                    "error_code": exception.code.value,
                    "severity": exception.severity.value,
                    "field": exception.field,
                    "error_description": exception.message,
                    "created_ts": row["created_at"] or datetime.now(timezone.utc),
                }
                if matching_error is not None:
                    connection.execute(
                        update(_message_errors)
                        .where(_message_errors.c.id == matching_error["id"])
                        .values(**error_values)
                    )
                    used_legacy_error_ids.add(matching_error["id"])
                else:
                    connection.execute(insert(_message_errors).values(**error_values))

        if "investigations" in legacy:
            rows = connection.execute(
                select(legacy["investigations"])
            ).mappings().all()
            for row in rows:
                result_payload = _decode_json_mapping(
                    row["result_payload"], "result_payload"
                )
                result = InvestigationResult.model_validate(result_payload)
                error_id = connection.execute(
                    select(_message_errors.c.id).where(
                        _message_errors.c.exception_id == result.exception_id
                    )
                ).scalar_one_or_none()
                if error_id is None:
                    raise RuntimeError(
                        "A legacy investigation has no matching validation "
                        "exception; consolidation stopped to protect the record."
                    )
                _insert_investigation_result(connection, result, error_id)

        _reset_postgresql_sequences(connection, engine.dialect.name)
        _drop_legacy_objects(connection, inspector, legacy_tables, engine.dialect.name)


def _find_legacy_message_id(
    transaction: TransactionInput,
    message_rows: Mapping[int, Mapping[str, Any]],
) -> int | None:
    transaction_values = transaction.model_dump()
    for message_id, row in message_rows.items():
        if row.get("status") != "INVALID":
            continue
        if all(
            row.get(name) == transaction_values[name]
            for name in transaction_values
        ):
            return message_id
    return None


def _decode_json_mapping(value: Any, field: str) -> Mapping[str, Any]:
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, Mapping):
        raise RuntimeError(f"Legacy {field} is not a JSON object.")
    return value


def _reset_postgresql_sequences(connection: Connection, dialect_name: str) -> None:
    if dialect_name != "postgresql":
        return
    for table_name in (
        "eairi_messages",
        "eairi_message_errors",
        "eairi_investigation_items",
    ):
        connection.exec_driver_sql(
            f"""
            SELECT setval(
                pg_get_serial_sequence('{table_name}', 'id'),
                COALESCE((SELECT MAX(id) FROM {table_name}), 1),
                EXISTS (SELECT 1 FROM {table_name})
            )
            """
        )


def _drop_legacy_objects(
    connection: Connection,
    inspector: Any,
    legacy_tables: set[str],
    dialect_name: str,
) -> None:
    if "transaction" in inspector.get_view_names():
        connection.exec_driver_sql('DROP VIEW "transaction"')
    for table_name in (
        "investigations",
        "validated_exceptions",
        "transaction_log",
        "message_error",
        "messages",
    ):
        if table_name in legacy_tables:
            connection.exec_driver_sql(f"DROP TABLE {table_name}")
    if dialect_name == "postgresql" and "transaction_log" in legacy_tables:
        connection.exec_driver_sql(
            "DROP FUNCTION IF EXISTS maintain_transaction_log_current_row()"
        )


def _utc_datetime(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _install_transaction_database_objects(engine: Engine) -> None:
    dialect_name = engine.dialect.name
    with engine.begin() as connection:
        if dialect_name == "postgresql":
            _install_postgresql_transaction_objects(connection)
        elif dialect_name == "sqlite":
            _install_sqlite_transaction_objects(connection)


def _install_postgresql_transaction_objects(connection: Connection) -> None:
    connection.exec_driver_sql(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS eairi_uq_transaction_current_identity
        ON eairi_transaction_log (
            uti,
            LEAST(upper(btrim(counterparty_id)), upper(btrim(other_counterparty_id))),
            GREATEST(upper(btrim(counterparty_id)), upper(btrim(other_counterparty_id)))
        )
        WHERE is_row_current = 'Y'
        """
    )
    connection.exec_driver_sql(
        """
        CREATE OR REPLACE FUNCTION eairi_maintain_transaction_current_row()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            identity_key text;
        BEGIN
            NEW.updated_ts := CURRENT_TIMESTAMP;

            IF TG_OP = 'INSERT' THEN
                identity_key := NEW.uti || chr(31)
                    || LEAST(
                        upper(btrim(NEW.counterparty_id)),
                        upper(btrim(NEW.other_counterparty_id))
                    ) || chr(31)
                    || GREATEST(
                        upper(btrim(NEW.counterparty_id)),
                        upper(btrim(NEW.other_counterparty_id))
                    );
                PERFORM pg_advisory_xact_lock(hashtext(identity_key));

                UPDATE eairi_transaction_log
                SET is_row_current = 'N'
                WHERE is_row_current = 'Y'
                  AND uti = NEW.uti
                  AND LEAST(
                        upper(btrim(counterparty_id)),
                        upper(btrim(other_counterparty_id))
                      ) = LEAST(
                        upper(btrim(NEW.counterparty_id)),
                        upper(btrim(NEW.other_counterparty_id))
                      )
                  AND GREATEST(
                        upper(btrim(counterparty_id)),
                        upper(btrim(other_counterparty_id))
                      ) = GREATEST(
                        upper(btrim(NEW.counterparty_id)),
                        upper(btrim(NEW.other_counterparty_id))
                      );
                NEW.is_row_current := 'Y';
            END IF;

            RETURN NEW;
        END
        $$
        """
    )
    connection.exec_driver_sql(
        """
        DROP TRIGGER IF EXISTS eairi_transaction_current_row_trigger
        ON eairi_transaction_log
        """
    )
    connection.exec_driver_sql(
        """
        CREATE TRIGGER eairi_transaction_current_row_trigger
        BEFORE INSERT OR UPDATE ON eairi_transaction_log
        FOR EACH ROW
        EXECUTE FUNCTION eairi_maintain_transaction_current_row()
        """
    )
    view_columns = ", ".join(
        ("id", *_MESSAGE_DATA_COLUMN_NAMES, "is_row_current", "updated_ts")
    )
    connection.exec_driver_sql(
        f"""
        CREATE OR REPLACE VIEW eairi_transaction_current AS
        SELECT {view_columns}
        FROM eairi_transaction_log
        WHERE is_row_current = 'Y'
        """
    )


def _install_sqlite_transaction_objects(connection: Connection) -> None:
    connection.exec_driver_sql(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS eairi_uq_transaction_current_identity
        ON eairi_transaction_log (
            uti,
            min(upper(trim(counterparty_id)), upper(trim(other_counterparty_id))),
            max(upper(trim(counterparty_id)), upper(trim(other_counterparty_id)))
        )
        WHERE is_row_current = 'Y'
        """
    )
    connection.exec_driver_sql("DROP VIEW IF EXISTS eairi_transaction_current")
    view_columns = ", ".join(
        ("id", *_MESSAGE_DATA_COLUMN_NAMES, "is_row_current", "updated_ts")
    )
    connection.exec_driver_sql(
        f"""
        CREATE VIEW eairi_transaction_current AS
        SELECT {view_columns}
        FROM eairi_transaction_log
        WHERE is_row_current = 'Y'
        """
    )
    connection.exec_driver_sql(
        "DROP TRIGGER IF EXISTS eairi_transaction_current_row_trigger"
    )
    connection.exec_driver_sql(
        """
        CREATE TRIGGER eairi_transaction_current_row_trigger
        AFTER INSERT ON eairi_transaction_log
        BEGIN
            UPDATE eairi_transaction_log
            SET is_row_current = 'Y', updated_ts = CURRENT_TIMESTAMP
            WHERE id = NEW.id;
        END
        """
    )
    connection.exec_driver_sql(
        "DROP TRIGGER IF EXISTS eairi_transaction_view_insert_trigger"
    )
    connection.exec_driver_sql(
        """
        CREATE TRIGGER eairi_transaction_view_insert_trigger
        INSTEAD OF INSERT ON eairi_transaction_current
        BEGIN
            UPDATE eairi_transaction_log
            SET is_row_current = 'N', updated_ts = CURRENT_TIMESTAMP
            WHERE is_row_current = 'Y'
              AND uti = NEW.uti
              AND min(upper(trim(counterparty_id)), upper(trim(other_counterparty_id)))
                    = min(upper(trim(NEW.counterparty_id)), upper(trim(NEW.other_counterparty_id)))
              AND max(upper(trim(counterparty_id)), upper(trim(other_counterparty_id)))
                    = max(upper(trim(NEW.counterparty_id)), upper(trim(NEW.other_counterparty_id)));

            INSERT INTO eairi_transaction_log (
                id,
                raw_payload,
                uti,
                reporting_entity,
                counterparty_id,
                other_counterparty_id,
                responsible_submitting_entity,
                instrument_type,
                asset_class,
                trade_timestamp,
                settlement_date,
                notional_amount,
                currency,
                direction,
                source_system,
                status,
                received_ts
            )
            VALUES (
                NEW.id,
                NEW.raw_payload,
                NEW.uti,
                NEW.reporting_entity,
                NEW.counterparty_id,
                NEW.other_counterparty_id,
                NEW.responsible_submitting_entity,
                NEW.instrument_type,
                NEW.asset_class,
                NEW.trade_timestamp,
                NEW.settlement_date,
                NEW.notional_amount,
                NEW.currency,
                NEW.direction,
                NEW.source_system,
                NEW.status,
                NEW.received_ts
            );
        END
        """
    )

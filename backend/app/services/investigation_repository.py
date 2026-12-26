import json
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from json import JSONDecodeError
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    create_engine,
    inspect,
    insert,
    select,
    text,
    update,
)
from sqlalchemy.engine import Connection, Engine, make_url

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

    def save_schema_invalid_request(
        self,
        raw_payload: bytes,
        errors: Sequence[Mapping[str, Any]],
        endpoint_path: str,
    ) -> None:
        raw_text = raw_payload.decode("utf-8", errors="replace")
        try:
            parsed_payload: Any = json.loads(raw_text)
            payload_is_json = True
        except JSONDecodeError:
            parsed_payload = raw_text
            payload_is_json = False

        if (
            payload_is_json
            and endpoint_path.endswith("/transactions/validate")
            and isinstance(parsed_payload, dict)
            and isinstance(parsed_payload.get("transactions"), list)
            and parsed_payload["transactions"]
        ):
            payloads = parsed_payload["transactions"]
            payload_texts = [
                json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                for payload in payloads
            ]
        else:
            payloads = [parsed_payload]
            payload_texts = [raw_text]

        error_rows_by_index: list[list[dict[str, str]]] = [
            [] for _ in payloads
        ]
        for error in errors:
            location = error.get("loc", ())
            error_index = _batch_item_index(location, endpoint_path)
            error_row = {
                "error_code": (
                    "SCHEMA_"
                    + str(error.get("type", "INVALID")).upper().replace(".", "_")
                ),
                "severity": ValidationSeverity.ERROR.value,
                "field": _schema_error_field(location),
                "error_description": _schema_error_description(error),
            }
            if error_index is not None and error_index < len(payloads):
                error_rows_by_index[error_index].append(error_row)
            else:
                for rows in error_rows_by_index:
                    rows.append(error_row)

        for rows in error_rows_by_index:
            if not rows:
                rows.append(
                    {
                        "error_code": "REQUEST_SCHEMA_INVALID",
                        "severity": ValidationSeverity.ERROR.value,
                        "field": "request",
                        "error_description": (
                            "The request was not processed because another item "
                            "in the request failed schema validation."
                        ),
                    }
                )

        received_at = datetime.now(timezone.utc)
        with self._engine.begin() as connection:
            for payload_text, error_rows in zip(
                payload_texts, error_rows_by_index, strict=True
            ):
                message_id = connection.execute(
                    insert(_messages)
                    .values(
                        raw_payload=payload_text,
                        status="INVALID",
                        received_ts=received_at,
                    )
                    .returning(_messages.c.id)
                ).scalar_one()
                connection.execute(
                    insert(_message_errors),
                    [
                        {
                            "message_id": message_id,
                            "exception_id": None,
                            "created_ts": received_at,
                            **error_row,
                        }
                        for error_row in error_rows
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

    def get_exception(self, exception_id: str) -> ValidatedExceptionRecord | None:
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

    def get_investigation(self, investigation_id: str) -> InvestigationResult | None:
        with self._engine.connect() as connection:
            header = connection.execute(
                select(_investigations).where(
                    _investigations.c.investigation_id == investigation_id
                )
            ).mappings().one_or_none()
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


def _batch_item_index(location: Any, endpoint_path: str) -> int | None:
    if not endpoint_path.endswith("/transactions/validate"):
        return None

    try:
        transactions_position = location.index("transactions")
        item_index = location[transactions_position + 1]
    except (AttributeError, IndexError, ValueError):
        return None

    return item_index if isinstance(item_index, int) else None


def _schema_error_field(location: Any) -> str:
    if not isinstance(location, Sequence) or isinstance(location, (str, bytes)):
        return "request"
    field = next((part for part in reversed(location) if isinstance(part, str)), None)
    return field or "request"


def _schema_error_description(error: Mapping[str, Any]) -> str:
    location = error.get("loc", ())
    location_text = ".".join(str(part) for part in location) or "request"
    return f"{location_text}: {error.get('msg', 'Invalid request')}"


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

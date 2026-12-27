import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import DateTime, bindparam, create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from backend.app.main import app
from backend.app.schemas.investigation import (
    InvestigationFindings,
    InvestigationResult,
)
from backend.app.schemas.transaction import TransactionInput
from backend.app.schemas.validation import (
    TransactionValidationResponse,
    ValidationCode,
    ValidationException,
    ValidationSeverity,
)
from backend.app.services.dashboard_dependencies import get_dashboard_service
from backend.app.services.dashboard_repository import DashboardRepository
from backend.app.services.dashboard_service import DashboardService
from backend.app.services.investigation_repository import InvestigationRepository

client = TestClient(app)
GENERATED_AT = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)


@pytest.fixture
def dashboard_environment(tmp_path):
    test_database_url = os.environ.get("DASHBOARD_TEST_DATABASE_URL")
    schema_admin_engine = None
    schema_name = None
    investigation_repository = None
    dashboard_service = None

    if test_database_url:
        base_url = make_url(test_database_url)
        if base_url.get_backend_name() != "postgresql":
            pytest.fail("DASHBOARD_TEST_DATABASE_URL must point to PostgreSQL.")
        if base_url.drivername in {"postgres", "postgresql"}:
            base_url = base_url.set(drivername="postgresql+psycopg")
        schema_name = f"dashboard_test_{uuid4().hex}"
        schema_admin_engine = create_engine(base_url, pool_pre_ping=True)
        with schema_admin_engine.begin() as connection:
            connection.execute(CreateSchema(schema_name))
        query = dict(base_url.query)
        query["options"] = f"-csearch_path={schema_name}"
        database_url = str(base_url.set(query=query))
    else:
        database_url = f"sqlite:///{tmp_path / 'dashboard.sqlite3'}"

    try:
        investigation_repository = InvestigationRepository(database_url)
        with investigation_repository._engine.begin() as connection:
            connection.exec_driver_sql("""
                CREATE TABLE eairi_knowledge_documents (
                    id INTEGER PRIMARY KEY,
                    status TEXT NOT NULL
                )
            """)
            connection.exec_driver_sql("""
                CREATE TABLE eairi_knowledge_chunks (
                    id INTEGER PRIMARY KEY,
                    document_id INTEGER NOT NULL
                )
            """)

        dashboard_repository = DashboardRepository(database_url)
        dashboard_service = DashboardService(dashboard_repository)
        app.dependency_overrides[get_dashboard_service] = (
            lambda: dashboard_service
        )
        yield investigation_repository, dashboard_service
    finally:
        app.dependency_overrides.pop(get_dashboard_service, None)
        if dashboard_service is not None:
            dashboard_service.close()
        if investigation_repository is not None:
            investigation_repository.close()
        if schema_admin_engine is not None and schema_name is not None:
            with schema_admin_engine.begin() as connection:
                connection.execute(DropSchema(schema_name, cascade=True))
            schema_admin_engine.dispose()


def make_transaction(uti: str) -> TransactionInput:
    return TransactionInput.model_validate(
        {
            "uti": uti,
            "reporting_entity": "ENTITY-1",
            "counterparty_id": "CP-1",
            "other_counterparty_id": "CP-2",
            "responsible_submitting_entity": "ENTITY-1",
            "instrument_type": "SWAP",
            "asset_class": "IR",
            "trade_timestamp": "2026-12-01",
            "settlement_date": "2026-12-02",
            "notional_amount": 100,
            "currency": "USD",
            "direction": "BUY",
            "source_system": "TEST",
        }
    )


def store_submission(
    repository: InvestigationRepository,
    *,
    uti: str,
    status: str,
    exceptions: list[ValidationException] | None = None,
) -> tuple[int, list[str]]:
    response = TransactionValidationResponse(
        uti=uti,
        status=status,
        message="Test submission.",
        exceptions=exceptions or [],
    )
    repository.save_validation_results(
        [make_transaction(uti)],
        [response],
    )
    with repository._engine.connect() as connection:
        message_id = connection.execute(
            text("SELECT id FROM eairi_messages WHERE uti = :uti"),
            {"uti": uti},
        ).scalar_one()
        exception_ids = connection.execute(
            text("""
                SELECT exception_id
                FROM eairi_message_errors
                WHERE message_id = :message_id
                ORDER BY id
            """),
            {"message_id": message_id},
        ).scalars().all()
    return message_id, list(exception_ids)


def set_message_received_at(
    repository: InvestigationRepository,
    message_id: int,
    value: datetime,
) -> None:
    statement = text("""
        UPDATE eairi_messages
        SET received_ts = :value
        WHERE id = :message_id
    """).bindparams(bindparam("value", type_=DateTime(timezone=True)))
    with repository._engine.begin() as connection:
        connection.execute(
            statement,
            {"value": value, "message_id": message_id},
        )


def set_exception_created_at(
    repository: InvestigationRepository,
    exception_id: str,
    value: datetime,
) -> None:
    statement = text("""
        UPDATE eairi_message_errors
        SET created_ts = :value
        WHERE exception_id = :exception_id
    """).bindparams(bindparam("value", type_=DateTime(timezone=True)))
    with repository._engine.begin() as connection:
        connection.execute(
            statement,
            {"value": value, "exception_id": exception_id},
        )


def store_investigation(
    repository: InvestigationRepository,
    exception_id: str,
    *,
    investigation_id: str | None = None,
    created_at: datetime,
) -> str:
    investigation_id = investigation_id or str(uuid4())
    repository.save_investigation(
        InvestigationResult(
            investigation_id=investigation_id,
            exception_id=exception_id,
            prompt_version="dashboard-test",
            findings=InvestigationFindings(
                likely_root_cause="Test cause.",
                analysis="Test analysis.",
                confidence=0.9,
                recommended_actions=["Review the source record."],
            ),
            evidence=[],
            created_at=created_at,
        )
    )
    return investigation_id


def error(code: ValidationCode) -> ValidationException:
    field_by_code = {
        ValidationCode.NOTIONAL_NOT_POSITIVE: "notional_amount",
        ValidationCode.CURRENCY_INVALID: "currency",
    }
    return ValidationException(
        code=code,
        severity=ValidationSeverity.ERROR,
        field=field_by_code[code],
        message=f"Invalid {field_by_code[code]}.",
    )


def test_dashboard_empty_dataset_has_default_window_and_zero_days(
    dashboard_environment,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.app.services import dashboard_service

    monkeypatch.setattr(dashboard_service, "_utc_now", lambda: GENERATED_AT)

    response = client.get("/api/v1/dashboard/summary")

    assert response.status_code == 200
    payload = response.json()
    assert payload["generated_at"] == "2026-12-27T12:00:00Z"
    assert payload["period"] == {
        "from": "2026-11-27T12:00:00Z",
        "to": "2026-12-27T12:00:00Z",
    }
    assert payload["submissions"]["total_count"] == 0
    assert payload["submissions"]["valid_count"] == 0
    assert payload["submissions"]["invalid_count"] == 0
    assert len(payload["submissions"]["daily"]) == 31
    assert all(day["total_count"] == 0 for day in payload["submissions"]["daily"])
    assert payload["exceptions"]["total_count"] == 0
    assert payload["exceptions"]["not_recorded_count"] == 0
    assert payload["exceptions"]["daily"] == [
        {"date": day["date"], "count": 0}
        for day in payload["submissions"]["daily"]
    ]
    assert payload["investigations"]["total_count"] == 0
    assert payload["investigations"]["daily"] == payload["exceptions"]["daily"]
    assert payload["exceptions"]["recent"] == []
    assert payload["current_transactions"]["valid_count"] == 0
    assert payload["knowledge_base"] == {
        "document_count": 0,
        "documents_by_status": [],
        "chunk_count": 0,
    }


def test_dashboard_period_counts_boundaries_multiple_errors_and_snapshots(
    dashboard_environment,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.app.services import dashboard_service

    repository, service = dashboard_environment
    monkeypatch.setattr(dashboard_service, "_utc_now", lambda: GENERATED_AT)

    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    end = datetime(2026, 12, 3, tzinfo=timezone.utc)
    first_message, first_errors = store_submission(
        repository,
        uti="DASH-INVALID-1",
        status="INVALID",
        exceptions=[
            error(ValidationCode.NOTIONAL_NOT_POSITIVE),
            error(ValidationCode.CURRENCY_INVALID),
        ],
    )
    second_message, second_errors = store_submission(
        repository,
        uti="DASH-INVALID-2",
        status="INVALID",
        exceptions=[error(ValidationCode.NOTIONAL_NOT_POSITIVE)],
    )
    valid_in_period, _ = store_submission(
        repository,
        uti="DASH-VALID-IN",
        status="VALID",
    )
    valid_outside_period, _ = store_submission(
        repository,
        uti="DASH-VALID-OUT",
        status="VALID",
    )
    excluded_message, excluded_errors = store_submission(
        repository,
        uti="DASH-EXCLUDED-END",
        status="INVALID",
        exceptions=[error(ValidationCode.CURRENCY_INVALID)],
    )

    set_message_received_at(repository, first_message, start)
    set_message_received_at(
        repository,
        second_message,
        end - timedelta(microseconds=1),
    )
    set_message_received_at(
        repository,
        valid_in_period,
        datetime(2026, 12, 2, 12, tzinfo=timezone.utc),
    )
    set_message_received_at(
        repository,
        valid_outside_period,
        datetime(2026, 11, 30, 12, tzinfo=timezone.utc),
    )
    set_message_received_at(repository, excluded_message, end)
    set_exception_created_at(repository, first_errors[0], start)
    set_exception_created_at(repository, first_errors[1], start)
    set_exception_created_at(
        repository,
        second_errors[0],
        end - timedelta(microseconds=1),
    )
    set_exception_created_at(repository, excluded_errors[0], end)

    investigation_time = datetime(2026, 12, 2, 1, tzinfo=timezone.utc)
    investigation_one = store_investigation(
        repository,
        first_errors[0],
        investigation_id="00000000-0000-0000-0000-000000000001",
        created_at=investigation_time,
    )
    investigation_two = store_investigation(
        repository,
        first_errors[0],
        investigation_id="00000000-0000-0000-0000-000000000002",
        created_at=investigation_time,
    )
    assert investigation_one != investigation_two

    with repository._engine.begin() as connection:
        connection.exec_driver_sql("""
            INSERT INTO eairi_knowledge_documents (id, status)
            VALUES (1, 'completed'), (2, 'failed')
        """)
        connection.exec_driver_sql("""
            INSERT INTO eairi_knowledge_chunks (id, document_id)
            VALUES (1, 1), (2, 1), (3, 2)
        """)

    select_statements: list[str] = []
    transaction_isolation_levels: list[str] = []

    def capture_read(
        connection,
        cursor,
        statement: str,
        parameters,
        context,
        executemany,
    ) -> None:
        _ = connection, cursor, parameters, context, executemany
        if statement.lstrip().upper().startswith(("SELECT", "WITH")):
            select_statements.append(statement)

    def capture_isolation(connection) -> None:
        transaction_isolation_levels.append(
            connection.get_isolation_level()
        )

    event.listen(service._repository._engine, "before_cursor_execute", capture_read)
    event.listen(service._repository._engine, "begin", capture_isolation)
    try:
        response = client.get(
            "/api/v1/dashboard/summary",
            params={
                "from": "2026-12-01T05:30:00+05:30",
                "to": "2026-12-03T05:30:00+05:30",
                "recent_limit": 10,
            },
        )
    finally:
        event.remove(
            service._repository._engine,
            "before_cursor_execute",
            capture_read,
        )
        event.remove(
            service._repository._engine,
            "begin",
            capture_isolation,
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["period"] == {
        "from": "2026-12-01T00:00:00Z",
        "to": "2026-12-03T00:00:00Z",
    }
    assert payload["submissions"] == {
        "total_count": 3,
        "valid_count": 1,
        "invalid_count": 2,
        "daily": [
            {
                "date": "2026-12-01",
                "total_count": 1,
                "valid_count": 0,
                "invalid_count": 1,
            },
            {
                "date": "2026-12-02",
                "total_count": 2,
                "valid_count": 1,
                "invalid_count": 1,
            },
        ],
    }
    assert payload["exceptions"]["total_count"] == 3
    assert payload["exceptions"]["not_recorded_count"] == 2
    assert payload["exceptions"]["by_severity"] == [
        {"severity": "ERROR", "count": 3}
    ]
    assert payload["exceptions"]["daily"] == [
        {"date": "2026-12-01", "count": 2},
        {"date": "2026-12-02", "count": 1},
    ]
    assert [item["message_error_id"] for item in payload["exceptions"]["recent"]] == [
        3,
        2,
        1,
    ]
    assert set(payload["exceptions"]["recent"][0]) == {
        "message_error_id",
        "message_id",
        "exception_id",
        "error_code",
        "severity",
        "field",
        "description",
        "created_at",
        "uti",
        "investigation_id",
        "investigation_status",
    }
    assert payload["exceptions"]["recent"][0]["investigation_status"] == (
        "NOT_RECORDED"
    )
    assert payload["exceptions"]["recent"][2]["investigation_id"] == (
        investigation_two
    )
    assert payload["investigations"]["total_count"] == 2
    assert payload["investigations"]["by_status"] == [
        {"status": "COMPLETED", "count": 2}
    ]
    assert payload["investigations"]["daily"] == [
        {"date": "2026-12-01", "count": 0},
        {"date": "2026-12-02", "count": 2},
    ]
    assert payload["current_transactions"] == {"valid_count": 2}
    assert payload["knowledge_base"] == {
        "document_count": 2,
        "documents_by_status": [
            {"status": "completed", "count": 1},
            {"status": "failed", "count": 1},
        ],
        "chunk_count": 3,
    }
    assert len(select_statements) == 6
    if service._repository._engine.dialect.name == "postgresql":
        assert transaction_isolation_levels == ["REPEATABLE READ"]


@pytest.mark.skipif(
    not os.environ.get("DASHBOARD_TEST_DATABASE_URL"),
    reason="Requires an isolated PostgreSQL test database.",
)
def test_postgresql_dashboard_uses_one_repeatable_read_snapshot(
    dashboard_environment,
) -> None:
    _, service = dashboard_environment
    dashboard_engine = service._repository._engine
    inserted_during_request = False

    def insert_document_after_first_read(
        connection,
        cursor,
        statement: str,
        parameters,
        context,
        executemany,
    ) -> None:
        nonlocal inserted_during_request
        _ = connection, cursor, parameters, context, executemany
        if (
            not inserted_during_request
            and statement.lstrip().upper().startswith(("SELECT", "WITH"))
        ):
            inserted_during_request = True
            with dashboard_engine.begin() as concurrent_connection:
                concurrent_connection.execute(
                    text("""
                        INSERT INTO eairi_knowledge_documents (id, status)
                        VALUES (9001, 'completed')
                    """)
                )

    event.listen(
        dashboard_engine,
        "after_cursor_execute",
        insert_document_after_first_read,
    )
    try:
        response = client.get("/api/v1/dashboard/summary")
    finally:
        event.remove(
            dashboard_engine,
            "after_cursor_execute",
            insert_document_after_first_read,
        )

    assert response.status_code == 200
    assert inserted_during_request
    assert response.json()["knowledge_base"]["document_count"] == 0
    with dashboard_engine.connect() as connection:
        inserted_count = connection.execute(
            text("""
                SELECT COUNT(*)
                FROM eairi_knowledge_documents
                WHERE id = 9001
            """)
        ).scalar_one()
    assert inserted_count == 1


@pytest.mark.parametrize(
    ("params", "expected_status"),
    [
        ({"from": "2026-12-01T00:00:00"}, 422),
        ({"from": "2026-12-01T00:00:00Z"}, 422),
        (
            {
                "from": "2026-12-02T00:00:00Z",
                "to": "2026-12-01T00:00:00Z",
            },
            422,
        ),
        (
            {
                "from": "2026-12-01T00:00:00Z",
                "to": "2026-12-01T00:00:00Z",
            },
            422,
        ),
        (
            {
                "from": "2025-01-01T00:00:00Z",
                "to": "2026-01-02T00:00:00.000001Z",
            },
            422,
        ),
        ({"recent_limit": 0}, 422),
        ({"recent_limit": 51}, 422),
    ],
)
def test_dashboard_rejects_invalid_query_parameters(
    dashboard_environment,
    params: dict[str, str | int],
    expected_status: int,
) -> None:
    response = client.get("/api/v1/dashboard/summary", params=params)

    assert response.status_code == expected_status


def test_dashboard_accepts_maximum_reporting_period(
    dashboard_environment,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.app.services import dashboard_service

    monkeypatch.setattr(dashboard_service, "_utc_now", lambda: GENERATED_AT)

    response = client.get(
        "/api/v1/dashboard/summary",
        params={
            "from": "2025-01-01T00:00:00Z",
            "to": "2026-01-02T00:00:00Z",
        },
    )

    assert response.status_code == 200
    assert len(response.json()["submissions"]["daily"]) == 366

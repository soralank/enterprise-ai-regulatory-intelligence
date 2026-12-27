from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text

from backend.app.main import app
from backend.app.schemas.investigation import (
    InvestigationFindings,
    InvestigationResult,
)
from backend.app.schemas.transaction import TransactionInput
from backend.app.schemas.validation import (
    ValidationCode,
    ValidationException,
    ValidationSeverity,
)
from backend.app.services.investigation_dependencies import (
    get_investigation_repository,
)
from backend.app.services.investigation_repository import InvestigationRepository

client = TestClient(app)


@pytest.fixture(autouse=True)
def repository(tmp_path):
    instance = InvestigationRepository(
        f"sqlite:///{tmp_path / 'exception-list.sqlite3'}"
    )
    app.dependency_overrides[get_investigation_repository] = lambda: instance
    yield instance
    app.dependency_overrides.clear()
    instance.close()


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


def store_exception(
    repository: InvestigationRepository,
    *,
    uti: str,
    code: ValidationCode = ValidationCode.NOTIONAL_NOT_POSITIVE,
) -> ValidationException:
    fields = {
        ValidationCode.NOTIONAL_NOT_POSITIVE: "notional_amount",
        ValidationCode.CURRENCY_INVALID: "currency",
    }
    exception = ValidationException(
        code=code,
        severity=ValidationSeverity.ERROR,
        field=fields[code],
        message=f"Test exception for {code.value}.",
    )
    repository.save_exception(exception, make_transaction(uti))
    return exception


def set_exception_created_at(
    repository: InvestigationRepository,
    exception_id: str,
    created_at: datetime,
) -> None:
    with repository._engine.begin() as connection:
        connection.execute(
            text(
                """
                UPDATE eairi_message_errors
                SET created_ts = :created_at
                WHERE exception_id = :exception_id
                """
            ),
            {
                "created_at": created_at.isoformat(),
                "exception_id": exception_id,
            },
        )


def store_investigation(
    repository: InvestigationRepository,
    exception_id: str,
    created_at: datetime,
) -> str:
    investigation_id = str(uuid4())
    repository.save_investigation(
        InvestigationResult(
            investigation_id=investigation_id,
            exception_id=exception_id,
            prompt_version="test",
            findings=InvestigationFindings(
                likely_root_cause="A test cause.",
                analysis="A test analysis.",
                confidence=0.9,
                recommended_actions=["Review the source record."],
            ),
            evidence=[],
            created_at=created_at,
        )
    )
    return investigation_id


def test_exception_list_returns_empty_page():
    response = client.get("/api/v1/exceptions")

    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "page": 1,
        "page_size": 50,
        "total_count": 0,
        "total_pages": 0,
    }


def test_exception_list_paginates_sorts_and_selects_latest_investigation(
    repository,
):
    older = store_exception(repository, uti="TXN10001")
    middle = store_exception(repository, uti="TXN10002")
    newest = store_exception(repository, uti="TXN10003")
    tied_time = datetime(2026, 12, 1, tzinfo=timezone.utc)
    newest_time = datetime(2026, 12, 2, tzinfo=timezone.utc)
    set_exception_created_at(repository, older.exception_id, tied_time)
    set_exception_created_at(repository, middle.exception_id, tied_time)
    set_exception_created_at(repository, newest.exception_id, newest_time)
    first_investigation = store_investigation(
        repository,
        middle.exception_id,
        tied_time,
    )
    latest_investigation = store_investigation(
        repository,
        middle.exception_id,
        datetime(2026, 12, 3, tzinfo=timezone.utc),
    )

    select_statements: list[str] = []

    def capture_select(
        connection,
        cursor,
        statement: str,
        parameters,
        context,
        executemany,
    ) -> None:
        _ = connection, cursor, parameters, context, executemany
        if statement.lstrip().upper().startswith("SELECT"):
            select_statements.append(statement)

    event.listen(repository._engine, "before_cursor_execute", capture_select)
    try:
        first_page = client.get(
            "/api/v1/exceptions",
            params={"page": 1, "page_size": 2},
        )
    finally:
        event.remove(repository._engine, "before_cursor_execute", capture_select)

    second_page = client.get(
        "/api/v1/exceptions",
        params={"page": 2, "page_size": 2},
    )

    assert first_page.status_code == 200
    first_payload = first_page.json()
    second_payload = second_page.json()
    assert first_payload["page"] == 1
    assert first_payload["page_size"] == 2
    assert first_payload["total_count"] == 3
    assert first_payload["total_pages"] == 2
    assert [item["exception_id"] for item in first_payload["items"]] == [
        newest.exception_id,
        middle.exception_id,
    ]
    assert first_payload["items"][0]["message_id"] > 0
    assert first_payload["items"][0]["message_error_id"] > 0
    assert first_payload["items"][0]["error_code"] == "NOTIONAL_NOT_POSITIVE"
    assert first_payload["items"][0]["description"]
    assert first_payload["items"][0]["created_at"].startswith("2026-12-02")
    assert first_payload["items"][0]["investigation_status"] == "NOT_RECORDED"
    assert first_payload["items"][1]["investigation_id"] == latest_investigation
    assert first_payload["items"][1]["investigation_id"] != first_investigation
    assert first_payload["items"][1]["investigation_status"] == "COMPLETED"
    assert second_payload["total_count"] == 3
    assert second_payload["total_pages"] == 2
    assert [item["exception_id"] for item in second_payload["items"]] == [
        older.exception_id
    ]
    assert len(select_statements) == 2


def test_exception_list_filters_and_counts_filtered_rows(repository):
    no_investigation = store_exception(repository, uti="TXN20001")
    another_no_investigation = store_exception(repository, uti="TXN20003")
    completed = store_exception(
        repository,
        uti="TXN20002",
        code=ValidationCode.CURRENCY_INVALID,
    )
    store_investigation(
        repository,
        completed.exception_id,
        datetime(2026, 12, 4, tzinfo=timezone.utc),
    )

    response = client.get(
        "/api/v1/exceptions",
        params={
            "error_code": "NOTIONAL_NOT_POSITIVE",
            "severity": "ERROR",
            "investigation_status": "NOT_RECORDED",
            "page_size": 1,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_count"] == 2
    assert payload["total_pages"] == 2
    assert len(payload["items"]) == 1
    assert payload["items"][0]["investigation_status"] == "NOT_RECORDED"

    second_filtered_page = client.get(
        "/api/v1/exceptions",
        params={
            "error_code": "NOTIONAL_NOT_POSITIVE",
            "severity": "ERROR",
            "investigation_status": "NOT_RECORDED",
            "page": 2,
            "page_size": 1,
        },
    )
    assert second_filtered_page.json()["total_count"] == 2
    assert second_filtered_page.json()["total_pages"] == 2
    assert {
        payload["items"][0]["exception_id"],
        second_filtered_page.json()["items"][0]["exception_id"],
    } == {
        no_investigation.exception_id,
        another_no_investigation.exception_id,
    }

    completed_response = client.get(
        "/api/v1/exceptions",
        params={"investigation_status": "COMPLETED"},
    )
    assert completed_response.json()["total_count"] == 1
    assert completed_response.json()["items"][0]["exception_id"] == (
        completed.exception_id
    )

    unmatched_response = client.get(
        "/api/v1/exceptions",
        params={"severity": "UNSUPPORTED"},
    )
    assert unmatched_response.json()["items"] == []
    assert unmatched_response.json()["total_count"] == 0


def test_schema_error_is_listed_without_exception_id():
    transaction = make_transaction("TXN30001").model_dump(mode="json")
    transaction.pop("uti")

    invalid_response = client.post(
        "/api/v1/transactions/preview",
        json=transaction,
    )
    response = client.get("/api/v1/exceptions")

    assert invalid_response.status_code == 422
    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["message_id"] > 0
    assert item["exception_id"] is None
    assert item["error_code"] == "SCHEMA_MISSING"
    assert item["investigation_id"] is None
    assert item["investigation_status"] == "NOT_RECORDED"


@pytest.mark.parametrize(
    ("params", "expected_status"),
    [
        ({"page": 0}, 422),
        ({"page_size": 0}, 422),
        ({"page_size": 101}, 422),
        ({"error_code": ""}, 422),
        ({"severity": ""}, 422),
        ({"investigation_status": ""}, 422),
    ],
)
def test_exception_list_rejects_invalid_query_parameters(
    params,
    expected_status,
):
    response = client.get("/api/v1/exceptions", params=params)

    assert response.status_code == expected_status

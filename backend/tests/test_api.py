
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.core.config import Settings
from backend.app.main import app, configure_cors
from backend.app.services import investigation_dependencies
from backend.app.services.investigation_dependencies import (
    get_investigation_repository,
)
from backend.app.services.investigation_repository import InvestigationRepository

client = TestClient(app)


@pytest.fixture(autouse=True)
def isolate_investigation_repository(tmp_path):
    repository = InvestigationRepository(
        f"sqlite:///{tmp_path / 'investigations.sqlite3'}"
    )
    app.dependency_overrides[get_investigation_repository] = lambda: repository
    yield repository
    app.dependency_overrides.clear()
    repository.close()


def valid_transaction():
    return {
        "uti": "TXN2001",
        "reporting_entity": "NORTHSTAR-01",
        "counterparty_id": "CP-201",
        "other_counterparty_id": "CP-301",
        "responsible_submitting_entity": "NORTHSTAR-OPS-01",
        "instrument_type": "SWAP",
        "asset_class": "IR",
        "trade_timestamp": "2026-12-01",
        "settlement_date": "2026-12-03",
        "notional_amount": 1500000,
        "currency": "USD",
        "direction": "BUY",
        "source_system": "TRADE-SYSTEM-A",
    }


def query_rows(repository, statement):
    with repository._engine.connect() as connection:
        return connection.execute(text(statement)).mappings().all()


def test_health_endpoint():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_valid_transaction_schema():
    response = client.post(
        "/api/v1/transactions/preview",
        json=valid_transaction(),
    )

    assert response.status_code == 200
    assert response.json()["status"] == "VALID"
    assert response.json()["uti"] == "TXN2001"
    assert response.json()["exceptions"] == []


def test_missing_required_field():
    transaction = valid_transaction()
    transaction.pop("uti")

    response = client.post(
        "/api/v1/transactions/preview",
        json=transaction,
    )

    assert response.status_code == 422


def test_negative_notional_returns_structured_validation_exception():
    transaction = valid_transaction()
    transaction["uti"] = "TXN2003"
    transaction["notional_amount"] = -500000

    response = client.post(
        "/api/v1/transactions/preview",
        json=transaction,
    )

    assert response.status_code == 200
    assert response.json()["status"] == "INVALID"
    exception = response.json()["exceptions"][0]
    assert exception["exception_id"]
    assert exception["code"] == "NOTIONAL_NOT_POSITIVE"
    assert exception["severity"] == "ERROR"
    assert exception["field"] == "notional_amount"
    assert exception["message"] == "Notional amount must be greater than zero."


def test_validation_api_persists_exception_context(request: pytest.FixtureRequest):
    repository = request.getfixturevalue("isolate_investigation_repository")
    transaction = valid_transaction()
    transaction["notional_amount"] = -10

    response = client.post(
        "/api/v1/transactions/preview",
        json=transaction,
    )

    assert response.status_code == 200
    exception_id = response.json()["exceptions"][0]["exception_id"]
    stored = repository.get_exception(exception_id)
    assert stored is not None
    assert stored.exception.code == "NOTIONAL_NOT_POSITIVE"
    assert stored.transaction.uti == transaction["uti"]


def test_validation_persists_messages_errors_and_only_logs_valid_transactions(
    request: pytest.FixtureRequest,
):
    repository = request.getfixturevalue("isolate_investigation_repository")
    valid = valid_transaction()
    invalid = valid_transaction()
    invalid["uti"] = "TXN2002"
    invalid["notional_amount"] = -10

    valid_response = client.post(
        "/api/v1/transactions/preview",
        json=valid,
    )
    invalid_response = client.post(
        "/api/v1/transactions/preview",
        json=invalid,
    )

    assert valid_response.json()["status"] == "VALID"
    assert invalid_response.json()["status"] == "INVALID"

    messages = query_rows(
        repository,
        "SELECT id, uti, status FROM eairi_messages ORDER BY id",
    )
    assert [(row["uti"], row["status"]) for row in messages] == [
        ("TXN2001", "VALID"),
        ("TXN2002", "INVALID"),
    ]
    assert all(row["id"] > 0 for row in messages)
    errors = query_rows(
        repository,
        "SELECT message_id, error_code FROM eairi_message_errors",
    )
    assert len(errors) == 1
    assert errors[0]["message_id"] == messages[1]["id"]
    assert errors[0]["error_code"] == "NOTIONAL_NOT_POSITIVE"
    assert query_rows(repository, "SELECT id FROM eairi_transaction_log") == [
        {"id": messages[0]["id"]}
    ]
    assert query_rows(repository, "SELECT id FROM eairi_transaction_current") == [
        {"id": messages[0]["id"]}
    ]


def test_transaction_log_keeps_history_by_uti_and_unordered_counterparty_pair(
    request: pytest.FixtureRequest,
):
    repository = request.getfixturevalue("isolate_investigation_repository")
    first = valid_transaction()
    second = valid_transaction()
    second["notional_amount"] = 2000
    second["counterparty_id"], second["other_counterparty_id"] = (
        second["other_counterparty_id"],
        second["counterparty_id"],
    )
    separate_pair = valid_transaction()
    separate_pair["counterparty_id"] = "CP-401"
    separate_pair["other_counterparty_id"] = "CP-402"

    for transaction in (first, second, separate_pair):
        response = client.post(
            "/api/v1/transactions/preview",
            json=transaction,
        )
        assert response.status_code == 200
        assert response.json()["status"] == "VALID"

    history = query_rows(
        repository,
        """
        SELECT uti, counterparty_id, other_counterparty_id,
               is_row_current, updated_ts
        FROM eairi_transaction_log
        ORDER BY id
        """,
    )
    assert [row["is_row_current"] for row in history] == ["N", "Y", "Y"]
    assert all(row["updated_ts"] for row in history)

    current = query_rows(
        repository,
        """
        SELECT uti, counterparty_id, other_counterparty_id, is_row_current
        FROM eairi_transaction_current
        """,
    )
    assert len(current) == 2
    assert {row["is_row_current"] for row in current} == {"Y"}
    assert {
        frozenset((row["counterparty_id"], row["other_counterparty_id"]))
        for row in current
    } == {
        frozenset(("CP-201", "CP-301")),
        frozenset(("CP-401", "CP-402")),
    }


def test_schema_invalid_transaction_is_recorded_with_message_error(
    request: pytest.FixtureRequest,
):
    repository = request.getfixturevalue("isolate_investigation_repository")
    transaction = valid_transaction()
    transaction.pop("uti")

    response = client.post(
        "/api/v1/transactions/preview",
        json=transaction,
    )

    assert response.status_code == 422
    assert response.headers["X-Validation-Error-Persistence"] == "persisted"
    messages = query_rows(
        repository,
        "SELECT id, status, raw_payload FROM eairi_messages",
    )
    assert len(messages) == 1
    assert messages[0]["status"] == "INVALID"
    assert '"notional_amount":1500000' in messages[0]["raw_payload"]
    errors = query_rows(
        repository,
        "SELECT message_id, error_code, error_description FROM eairi_message_errors",
    )
    assert len(errors) == 1
    assert errors[0]["message_id"] == messages[0]["id"]
    assert errors[0]["error_code"] == "SCHEMA_MISSING"
    assert "uti" in errors[0]["error_description"]
    assert query_rows(repository, "SELECT id FROM eairi_transaction_log") == []


def test_schema_invalid_batch_records_item_errors_against_each_message(
    request: pytest.FixtureRequest,
):
    repository = request.getfixturevalue("isolate_investigation_repository")
    invalid = valid_transaction()
    invalid["uti"] = "TXN2201"
    invalid.pop("currency")
    valid = valid_transaction()
    valid["uti"] = "TXN2202"

    response = client.post(
        "/api/v1/transactions/validate",
        json={"transactions": [invalid, valid]},
    )

    assert response.status_code == 422
    assert response.headers["X-Validation-Error-Persistence"] == "persisted"
    stored = query_rows(
        repository,
        """
        SELECT m.raw_payload, e.error_code, e.field
        FROM eairi_messages AS m
        JOIN eairi_message_errors AS e ON e.message_id = m.id
        ORDER BY m.id
        """,
    )
    assert [row["error_code"] for row in stored] == [
        "SCHEMA_MISSING",
        "REQUEST_SCHEMA_INVALID",
    ]
    assert [row["field"] for row in stored] == ["currency", "request"]
    assert "TXN2201" in stored[0]["raw_payload"]
    assert "TXN2202" in stored[1]["raw_payload"]


def test_schema_invalid_transaction_reports_persistence_failure():
    class FailingRepository:
        def save_schema_invalid_messages(
            self,
            messages: object,
        ) -> None:
            _ = messages
            raise SQLAlchemyError("database unavailable")

    app.dependency_overrides[get_investigation_repository] = (
        lambda: FailingRepository()
    )
    transaction = valid_transaction()
    transaction.pop("uti")

    response = client.post(
        "/api/v1/transactions/preview",
        json=transaction,
    )

    assert response.status_code == 422
    assert response.headers["X-Validation-Error-Persistence"] == "failed"
    assert response.json()["detail"]


def test_investigation_agent_uses_repository_dependency_override(monkeypatch):
    def unexpected_repository_lookup():
        pytest.fail("Agent factory bypassed its injected repository")

    monkeypatch.setattr(
        investigation_dependencies,
        "get_investigation_repository",
        unexpected_repository_lookup,
    )

    response = client.post(
        "/api/v1/exceptions/missing-exception/investigate",
    )

    assert response.status_code == 404


def test_configured_cors_allows_explicit_frontend_origin():
    application = FastAPI()
    configure_cors(application, ["http://localhost:5173"])

    response = TestClient(application).options(
        "/resource",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == (
        "http://localhost:5173"
    )


def test_cors_allowed_origins_load_from_environment(monkeypatch):
    monkeypatch.setenv(
        "CORS_ALLOWED_ORIGINS",
        '["http://localhost:3000"]',
    )

    configured = Settings()

    assert configured.cors_allowed_origins == ["http://localhost:3000"]


def test_production_rejects_wildcard_cors_origin():
    with pytest.raises(ValidationError, match="Wildcard CORS origins"):
        Settings.model_validate(
            {
                "environment": "production",
                "cors_allowed_origins": ["*"],
            }
        )


def test_zero_notional_is_invalid():
    transaction = valid_transaction()

    transaction["notional_amount"] = 0
    response = client.post(
        "/api/v1/transactions/preview",
        json=transaction,
    )

    assert response.status_code == 200
    assert response.json()["exceptions"][0]["code"] == "NOTIONAL_NOT_POSITIVE"


def test_batch_validation_allows_the_same_counterparty_pair_in_either_order():
    first = valid_transaction()
    second = valid_transaction()
    second["counterparty_id"], second["other_counterparty_id"] = (
        second["other_counterparty_id"],
        second["counterparty_id"],
    )

    response = client.post(
        "/api/v1/transactions/validate",
        json={"transactions": [first, second]},
    )

    assert response.status_code == 200
    assert [result["status"] for result in response.json()] == ["VALID", "VALID"]


def test_batch_validation_rejects_identical_submissions():
    transaction = valid_transaction()

    response = client.post(
        "/api/v1/transactions/validate",
        json={"transactions": [transaction, transaction]},
    )

    assert response.status_code == 200
    results = response.json()
    assert [result["status"] for result in results] == ["INVALID", "INVALID"]
    assert [
        result["exceptions"][0]["code"] for result in results
    ] == ["DUPLICATE_SUBMISSION", "DUPLICATE_SUBMISSION"]


def test_batch_validation_rejects_reuse_with_exactly_one_counterparty_changed():
    first = valid_transaction()
    second = valid_transaction()
    second["other_counterparty_id"] = "CP-401"
    second["notional_amount"] = 100

    response = client.post(
        "/api/v1/transactions/validate",
        json={"transactions": [first, second]},
    )

    assert response.status_code == 200
    results = response.json()
    assert [result["status"] for result in results] == ["INVALID", "INVALID"]
    assert [
        exception["code"] for result in results for exception in result["exceptions"]
    ] == ["UTI_COUNTERPARTY_CONFLICT", "UTI_COUNTERPARTY_CONFLICT"]


def test_batch_validation_allows_reuse_with_a_disjoint_counterparty_pair():
    first = valid_transaction()
    second = valid_transaction()
    second["counterparty_id"] = "CP-401"
    second["other_counterparty_id"] = "CP-402"

    response = client.post(
        "/api/v1/transactions/validate",
        json={"transactions": [first, second]},
    )

    assert response.status_code == 200
    assert [result["status"] for result in response.json()] == ["VALID", "VALID"]


def test_uti_must_be_ascii_alphanumeric():
    transaction = valid_transaction()
    transaction["uti"] = "TXN2001-"

    response = client.post(
        "/api/v1/transactions/preview",
        json=transaction,
    )

    assert response.status_code == 200
    assert response.json()["exceptions"][0]["code"] == "UTI_FORMAT_INVALID"


def test_asset_class_must_be_supported():
    transaction = valid_transaction()
    transaction["asset_class"] = "EQ"

    response = client.post(
        "/api/v1/transactions/preview",
        json=transaction,
    )

    assert response.status_code == 200
    assert response.json()["exceptions"][0]["code"] == "ASSET_CLASS_INVALID"


def test_all_supported_asset_classes_are_valid():
    transactions = []
    for index, asset_class in enumerate(("CO", "FX", "IR"), start=1):
        transaction = valid_transaction()
        transaction["uti"] = f"TXN20{index:02}"
        transaction["asset_class"] = asset_class
        transactions.append(transaction)

    response = client.post(
        "/api/v1/transactions/validate",
        json={"transactions": transactions},
    )

    assert response.status_code == 200
    assert [result["status"] for result in response.json()] == [
        "VALID",
        "VALID",
        "VALID",
    ]


def test_uti_generation_is_alphanumeric_and_limited_to_five_per_hour():
    responses = [
        client.post("/api/v1/utis/generate")
        for _ in range(6)
    ]

    assert all(response.status_code == 201 for response in responses[:5])
    generated_utis = [response.json()["uti"] for response in responses[:5]]
    assert all(
        len(uti) == 20 and uti.isascii() and uti.isalnum()
        for uti in generated_utis
    )
    assert len(set(generated_utis)) == 5
    assert responses[5].status_code == 429
    assert 1 <= int(responses[5].headers["Retry-After"]) <= 3600


def test_validation_reports_mandatory_counterparty_currency_and_date_failures():
    transaction = valid_transaction()
    transaction.update(
        {
            "reporting_entity": " ",
            "counterparty_id": "UNKNOWN",
            "other_counterparty_id": "CP-301",
            "currency": "XYZ",
            "settlement_date": "2026-11-30",
        }
    )

    response = client.post(
        "/api/v1/transactions/preview",
        json=transaction,
    )

    assert response.status_code == 200
    exceptions = response.json()["exceptions"]
    assert [exception["code"] for exception in exceptions] == [
        "REQUIRED_ATTRIBUTE_MISSING",
        "COUNTERPARTY_UNKNOWN",
        "CURRENCY_INVALID",
        "SETTLEMENT_BEFORE_TRADE",
    ]
    assert all(exception["severity"] == "ERROR" for exception in exceptions)


def test_identical_counterparties_are_invalid():
    transaction = valid_transaction()
    transaction["other_counterparty_id"] = transaction["counterparty_id"]

    response = client.post(
        "/api/v1/transactions/preview",
        json=transaction,
    )

    assert response.status_code == 200
    assert response.json()["exceptions"][0]["code"] == "COUNTERPARTIES_IDENTICAL"


def test_unexpected_field_is_rejected():
    transaction = valid_transaction()
    transaction["transaction_id"] = transaction["uti"]

    response = client.post(
        "/api/v1/transactions/preview",
        json=transaction,
    )

    assert response.status_code == 422

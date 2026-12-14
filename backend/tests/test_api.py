
from fastapi.testclient import TestClient

from backend.app.main import app

client = TestClient(app)


def valid_transaction():
    return {
        "uti": "TXN-2001",
        "reporting_entity": "NORTHSTAR-01",
        "counterparty_id": "CP-201",
        "other_counterparty_id": "CP-301",
        "responsible_submitting_entity": "NORTHSTAR-OPS-01",
        "instrument_type": "SWAP",
        "trade_timestamp": "2026-12-01",
        "settlement_date": "2026-12-03",
        "notional_amount": 1500000,
        "currency": "USD",
        "direction": "BUY",
        "source_system": "TRADE-SYSTEM-A",
    }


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
    assert response.json()["status"] == "SCHEMA_VALID"
    assert response.json()["uti"] == "TXN-2001"


def test_missing_required_field():
    transaction = valid_transaction()
    transaction.pop("uti")

    response = client.post(
        "/api/v1/transactions/preview",
        json=transaction,
    )

    assert response.status_code == 422


def test_negative_notional_passes_schema_validation():
    transaction = valid_transaction()
    transaction["uti"] = "TXN-2003"
    transaction["notional_amount"] = -500000

    response = client.post(
        "/api/v1/transactions/preview",
        json=transaction,
    )

    assert response.status_code == 200
    assert response.json()["status"] == "SCHEMA_VALID"


def test_unexpected_field_is_rejected():
    transaction = valid_transaction()
    transaction["transaction_id"] = transaction["uti"]

    response = client.post(
        "/api/v1/transactions/preview",
        json=transaction,
    )

    assert response.status_code == 422

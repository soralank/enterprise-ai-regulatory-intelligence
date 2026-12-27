from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import text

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
from backend.app.services.auth_dependencies import get_current_user
from backend.app.services.authentication import AuthenticatedUser
from backend.app.services.investigation_dependencies import (
    get_investigation_repository,
)
from backend.app.services.investigation_repository import InvestigationRepository


def _transaction(uti: str) -> TransactionInput:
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


def _store_exception(
    repository: InvestigationRepository,
    uti: str,
    client_id: str,
) -> str:
    exception = ValidationException(
        code=ValidationCode.NOTIONAL_NOT_POSITIVE,
        severity=ValidationSeverity.ERROR,
        field="notional_amount",
        message="Notional amount must be positive.",
    )
    repository.save_exception(exception, _transaction(uti))
    with repository._engine.begin() as connection:
        connection.execute(
            text(
                """
                UPDATE eairi_messages
                SET client_id = :client_id
                WHERE id = (
                    SELECT message_id
                    FROM eairi_message_errors
                    WHERE exception_id = :exception_id
                )
                """
            ),
            {"client_id": client_id, "exception_id": exception.exception_id},
        )
    return exception.exception_id


def _user(role: str, client_id: str) -> AuthenticatedUser:
    return AuthenticatedUser(
        user_id=f"user-{client_id}",
        email=f"{client_id}@example.test",
        role=role,
        client_id=client_id,
        client_name=client_id,
    )


def test_clients_are_isolated_and_platform_admin_can_access_both(tmp_path):
    repository = InvestigationRepository(
        f"sqlite:///{tmp_path / 'client-isolation.sqlite3'}"
    )
    exception_a = _store_exception(repository, "CLIENTA001", "client-a")
    exception_b = _store_exception(repository, "CLIENTB001", "client-b")
    result_b = InvestigationResult(
        investigation_id="investigation-client-b",
        exception_id=exception_b,
        prompt_version="test",
        findings=InvestigationFindings(
            likely_root_cause="Test cause.",
            analysis="Test analysis.",
            confidence=0.9,
            recommended_actions=["Review the source record."],
        ),
        evidence=[],
        created_at=datetime.now(timezone.utc),
    )
    repository.save_investigation(result_b)
    current_user = _user("CLIENT_USER", "client-a")
    app.dependency_overrides[get_current_user] = lambda: current_user
    app.dependency_overrides[get_investigation_repository] = lambda: repository

    try:
        client = TestClient(app)
        denied_investigation = client.post(
            f"/api/v1/exceptions/{exception_b}/investigate"
        )
        assert denied_investigation.status_code == 404

        denied_detail = client.get(
            f"/api/v1/investigations/{result_b.investigation_id}"
        )
        assert denied_detail.status_code == 404

        visible_to_client_a = client.get("/api/v1/exceptions")
        assert visible_to_client_a.status_code == 200
        assert {
            item["exception_id"] for item in visible_to_client_a.json()["items"]
        } == {exception_a}

        current_user = _user("PLATFORM_ADMIN", "platform")
        admin_exceptions = client.get("/api/v1/exceptions")
        assert admin_exceptions.status_code == 200
        assert {
            item["exception_id"] for item in admin_exceptions.json()["items"]
        } == {exception_a, exception_b}

        admin_detail = client.get(
            f"/api/v1/investigations/{result_b.investigation_id}"
        )
        assert admin_detail.status_code == 200
    finally:
        app.dependency_overrides.clear()
        repository.close()

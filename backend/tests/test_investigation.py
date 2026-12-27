import json
import sqlite3
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from backend.agents.investigation_agent import InvestigationAgent
from backend.app.main import app
from backend.app.schemas.investigation import (
    EvidenceDocument,
    EvidenceReference,
    InvestigationFindings,
    InvestigationResult,
    ValidatedExceptionRecord,
)
from backend.app.schemas.transaction import TransactionInput
from backend.app.schemas.validation import (
    ValidationCode,
    ValidationException,
    ValidationSeverity,
)
from backend.app.services.investigation_dependencies import (
    get_investigation_agent,
    get_investigation_repository,
)
from backend.app.services.investigation_repository import InvestigationRepository
from backend.app.services.llm_provider import (
    LLMConfigurationError,
    LLMTransientError,
)
from backend.tools.evidence_retrieval import EvidenceRetriever
from backend.workflows.investigation_graph import (
    InvestigationOutputValidationError,
    InvestigationRetriesExhausted,
    ValidatedExceptionNotFound,
)

client = TestClient(app)
EVIDENCE = EvidenceDocument(
    evidence_id="docs/requirements.md#fr-02-deterministic-validation",
    title="FR-02: Deterministic Validation",
    source_uri="docs/requirements.md#fr-02-deterministic-validation",
    excerpt="Notional amounts must be positive.",
)


def valid_transaction() -> TransactionInput:
    return TransactionInput.model_validate(
        {
            "uti": "TXN9001",
            "reporting_entity": "NORTHSTAR-01",
            "counterparty_id": "CP-901",
            "other_counterparty_id": "CP-902",
            "responsible_submitting_entity": "NORTHSTAR-OPS-01",
            "instrument_type": "SWAP",
            "asset_class": "IR",
            "trade_timestamp": "2026-12-01",
            "settlement_date": "2026-12-03",
            "notional_amount": 1000,
            "currency": "USD",
            "direction": "BUY",
            "source_system": "TEST",
        }
    )


def validation_exception() -> ValidationException:
    return ValidationException(
        exception_id="8a27fd4e-62f0-4b6a-9c89-122da972b0ab",
        code=ValidationCode.NOTIONAL_NOT_POSITIVE,
        severity=ValidationSeverity.ERROR,
        field="notional_amount",
        message="Notional amount must be greater than zero.",
    )


class StaticEvidenceRetriever(EvidenceRetriever):
    def __init__(self) -> None:
        pass

    def retrieve(
        self,
        record: ValidatedExceptionRecord,
        limit: int = 3,
    ) -> list[EvidenceDocument]:
        _ = record
        return [EVIDENCE][:limit]


class FakeLLMProvider:
    def __init__(self, responses: list[str] | None = None) -> None:
        self.responses = responses or [
            InvestigationFindings(
                likely_root_cause="The submitted value is non-positive.",
                analysis="The validator reports a notional amount below its minimum.",
                confidence=0.9,
                evidence_references=[
                    EvidenceReference(
                        evidence_id=EVIDENCE.evidence_id,
                        relevance="The guidance requires positive notional.",
                    )
                ],
                recommended_actions=["Confirm the source notional amount."],
                uncertainties=[],
            ).model_dump_json()
        ]
        self.calls = 0
        self.last_prompts: tuple[str, str] | None = None

    def generate(self, system_prompt: str, user_prompt: str) -> str:
        self.last_prompts = (system_prompt, user_prompt)
        response = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
        return response


@pytest.fixture
def repository(tmp_path):
    instance = InvestigationRepository(
        f"sqlite:///{tmp_path / 'investigations.sqlite3'}"
    )
    yield instance
    instance.close()


def store_exception(repository: InvestigationRepository) -> str:
    exception = validation_exception()
    repository.save_exception(exception, valid_transaction())
    return exception.exception_id


def test_investigation_is_stored_in_columns_and_related_items(repository):
    exception_id = store_exception(repository)
    agent = InvestigationAgent(
        repository=repository,
        evidence_retriever=StaticEvidenceRetriever(),
        llm_provider=FakeLLMProvider(),
        retry_delay_seconds=0,
    )

    result = agent.investigate(exception_id)

    with repository._engine.connect() as connection:
        header = connection.execute(
            text(
                """
                SELECT likely_root_cause, analysis, confidence, prompt_version
                FROM eairi_investigations
                WHERE investigation_id = :investigation_id
                """
            ),
            {"investigation_id": result.investigation_id},
        ).mappings().one()
        items = connection.execute(
            text(
                """
                SELECT item_type, evidence_id, content,
                       external_storage_provider, external_storage_id
                FROM eairi_investigation_items
                WHERE investigation_id = :investigation_id
                ORDER BY item_type, position
                """
            ),
            {"investigation_id": result.investigation_id},
        ).mappings().all()

    assert header["likely_root_cause"] == result.findings.likely_root_cause
    assert header["analysis"] == result.findings.analysis
    assert header["confidence"] == result.findings.confidence
    assert header["prompt_version"] == result.prompt_version
    assert [item["item_type"] for item in items] == [
        "EVIDENCE",
        "EVIDENCE_REFERENCE",
        "RECOMMENDED_ACTION",
    ]
    assert all(
        item["external_storage_provider"] is None
        and item["external_storage_id"] is None
        for item in items
    )


def test_legacy_tables_are_consolidated_without_losing_investigation(tmp_path):
    database_path = tmp_path / "legacy.sqlite3"
    exception = validation_exception()
    transaction = valid_transaction()
    created_at = datetime.now(timezone.utc)
    findings = InvestigationFindings(
        likely_root_cause="The submitted value is non-positive.",
        analysis="The validator reports a notional amount below its minimum.",
        confidence=0.9,
        evidence_references=[
            EvidenceReference(
                evidence_id=EVIDENCE.evidence_id,
                relevance="The guidance requires positive notional.",
            )
        ],
        recommended_actions=["Confirm the source notional amount."],
        uncertainties=[],
    )
    result = InvestigationResult(
        investigation_id="4de395f3-a627-4fa9-9bc5-b8331b9cc99d",
        exception_id=exception.exception_id,
        prompt_version="investigation-v1",
        findings=findings,
        evidence=[EVIDENCE],
        created_at=created_at,
    )
    connection = sqlite3.connect(database_path)
    connection.executescript(
        """
        CREATE TABLE messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            raw_payload TEXT NOT NULL,
            uti TEXT,
            reporting_entity TEXT,
            counterparty_id TEXT,
            other_counterparty_id TEXT,
            responsible_submitting_entity TEXT,
            instrument_type TEXT,
            asset_class TEXT,
            trade_timestamp DATE,
            settlement_date DATE,
            notional_amount NUMERIC,
            currency TEXT,
            direction TEXT,
            source_system TEXT,
            status VARCHAR(10) NOT NULL,
            received_ts DATETIME NOT NULL
        );
        CREATE TABLE message_error (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            message_id INTEGER NOT NULL,
            error_code VARCHAR(100) NOT NULL,
            error_description TEXT NOT NULL
        );
        CREATE TABLE transaction_log (
            id INTEGER PRIMARY KEY,
            raw_payload TEXT NOT NULL,
            uti TEXT,
            reporting_entity TEXT,
            counterparty_id TEXT,
            other_counterparty_id TEXT,
            responsible_submitting_entity TEXT,
            instrument_type TEXT,
            asset_class TEXT,
            trade_timestamp DATE,
            settlement_date DATE,
            notional_amount NUMERIC,
            currency TEXT,
            direction TEXT,
            source_system TEXT,
            status VARCHAR(10) NOT NULL,
            received_ts DATETIME NOT NULL,
            is_row_current VARCHAR(1) NOT NULL,
            updated_ts DATETIME NOT NULL
        );
        CREATE TABLE validated_exceptions (
            exception_id VARCHAR(36) PRIMARY KEY,
            exception_payload JSON NOT NULL,
            transaction_payload JSON NOT NULL,
            created_at DATETIME NOT NULL
        );
        CREATE TABLE investigations (
            investigation_id VARCHAR(36) PRIMARY KEY,
            exception_id VARCHAR(36) NOT NULL,
            result_payload JSON NOT NULL,
            created_at DATETIME NOT NULL
        );
        CREATE VIEW "transaction" AS
            SELECT * FROM transaction_log WHERE is_row_current = 'Y';
        """
    )
    transaction_data = transaction.model_dump(mode="json")
    connection.execute(
        """
        INSERT INTO messages (
            raw_payload, uti, reporting_entity, counterparty_id,
            other_counterparty_id, responsible_submitting_entity,
            instrument_type, asset_class, trade_timestamp, settlement_date,
            notional_amount, currency, direction, source_system, status, received_ts
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            json.dumps(transaction_data),
            transaction.uti,
            transaction.reporting_entity,
            transaction.counterparty_id,
            transaction.other_counterparty_id,
            transaction.responsible_submitting_entity,
            transaction.instrument_type,
            transaction.asset_class,
            transaction.trade_timestamp.isoformat(),
            transaction.settlement_date.isoformat(),
            str(transaction.notional_amount),
            transaction.currency,
            transaction.direction,
            transaction.source_system,
            "INVALID",
            created_at.isoformat(),
        ),
    )
    connection.execute(
        "INSERT INTO message_error (message_id, error_code, error_description) "
        "VALUES (1, ?, ?)",
        (exception.code.value, exception.message),
    )
    connection.execute(
        """
        INSERT INTO validated_exceptions (
            exception_id, exception_payload, transaction_payload, created_at
        ) VALUES (?, ?, ?, ?)
        """,
        (
            exception.exception_id,
            exception.model_dump_json(),
            json.dumps(transaction_data),
            created_at.isoformat(),
        ),
    )
    connection.execute(
        """
        INSERT INTO investigations (
            investigation_id, exception_id, result_payload, created_at
        ) VALUES (?, ?, ?, ?)
        """,
        (
            result.investigation_id,
            result.exception_id,
            result.model_dump_json(),
            created_at.isoformat(),
        ),
    )
    connection.commit()
    connection.close()

    repository = InvestigationRepository(f"sqlite:///{database_path}")
    try:
        stored_exception = repository.get_exception(exception.exception_id)
        stored_result = repository.get_investigation(result.investigation_id)
        table_names = set(
            inspect(repository._engine).get_table_names()
        )
    finally:
        repository.close()

    assert stored_exception is not None
    assert stored_exception.exception == exception
    assert stored_exception.transaction == transaction
    assert stored_result == result
    assert {
        "eairi_messages",
        "eairi_message_errors",
        "eairi_transaction_log",
        "eairi_investigations",
        "eairi_investigation_items",
    }.issubset(table_names)
    assert not {
        "messages",
        "message_error",
        "transaction_log",
        "validated_exceptions",
        "investigations",
    }.intersection(table_names)


def test_investigation_graph_retrieves_analyzes_and_persists(repository):
    exception_id = store_exception(repository)
    provider = FakeLLMProvider()
    agent = InvestigationAgent(
        repository=repository,
        evidence_retriever=StaticEvidenceRetriever(),
        llm_provider=provider,
        retry_delay_seconds=0,
    )

    result = agent.investigate(exception_id)

    persisted = repository.get_investigation(result.investigation_id)
    assert result.exception_id == exception_id
    assert result.prompt_version == "investigation-v1"
    assert result.findings.likely_root_cause
    assert result.evidence[0].evidence_id == EVIDENCE.evidence_id
    assert persisted == result
    assert provider.calls == 1


def test_investigation_returns_not_found_for_unknown_exception(repository):
    agent = InvestigationAgent(
        repository=repository,
        evidence_retriever=StaticEvidenceRetriever(),
        llm_provider=FakeLLMProvider(),
        retry_delay_seconds=0,
    )

    with pytest.raises(ValidatedExceptionNotFound):
        agent.investigate("missing-exception")


def test_invalid_model_output_retries_only_up_to_the_limit(repository):
    exception_id = store_exception(repository)
    provider = FakeLLMProvider(responses=["not-json"])
    agent = InvestigationAgent(
        repository=repository,
        evidence_retriever=StaticEvidenceRetriever(),
        llm_provider=provider,
        retry_delay_seconds=0,
    )

    with pytest.raises(InvestigationOutputValidationError):
        agent.investigate(exception_id)

    assert provider.calls == 3


def test_unknown_evidence_reference_is_rejected(repository):
    exception_id = store_exception(repository)
    findings = InvestigationFindings(
        likely_root_cause="The submitted value is non-positive.",
        analysis="This response cites evidence that was not retrieved.",
        confidence=0.5,
        evidence_references=[
            EvidenceReference(
                evidence_id="unretrieved-document",
                relevance="Not available to this investigation.",
            )
        ],
        recommended_actions=["Review the reported notional."],
        uncertainties=["The cited reference is unavailable."],
    ).model_dump_json()
    provider = FakeLLMProvider(responses=[findings])
    agent = InvestigationAgent(
        repository=repository,
        evidence_retriever=StaticEvidenceRetriever(),
        llm_provider=provider,
        retry_delay_seconds=0,
    )

    with pytest.raises(InvestigationOutputValidationError):
        agent.investigate(exception_id)

    assert provider.calls == 3


def test_transient_provider_failures_are_bounded(repository):
    exception_id = store_exception(repository)

    class TransientProvider:
        calls = 0
        last_prompts: tuple[str, str] | None = None

        def generate(self, system_prompt: str, user_prompt: str) -> str:
            self.calls += 1
            self.last_prompts = (system_prompt, user_prompt)
            raise LLMTransientError("temporary network failure")

    provider = TransientProvider()
    agent = InvestigationAgent(
        repository=repository,
        evidence_retriever=StaticEvidenceRetriever(),
        llm_provider=provider,
        retry_delay_seconds=0,
    )

    with pytest.raises(InvestigationRetriesExhausted):
        agent.investigate(exception_id)

    assert provider.calls == 3


def test_retriever_uses_existing_project_documentation():
    record = ValidatedExceptionRecord(
        exception=validation_exception(),
        transaction=valid_transaction(),
        created_at=datetime.now(timezone.utc),
    )

    evidence = EvidenceRetriever().retrieve(record)

    assert evidence
    assert any("architecture.md" in item.source_uri for item in evidence)


def test_investigation_api_persists_and_returns_result(repository):
    exception_id = store_exception(repository)
    provider = FakeLLMProvider()
    agent = InvestigationAgent(
        repository=repository,
        evidence_retriever=StaticEvidenceRetriever(),
        llm_provider=provider,
        retry_delay_seconds=0,
    )
    previous_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_investigation_repository] = lambda: repository
    app.dependency_overrides[get_investigation_agent] = lambda: agent

    try:
        response = client.post(
            f"/api/v1/exceptions/{exception_id}/investigate",
        )
        assert response.status_code == 201
        result = response.json()

        persisted = client.get(
            f"/api/v1/investigations/{result['investigation_id']}"
        )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)

    assert persisted.status_code == 200
    assert persisted.json()["exception_id"] == exception_id


def test_investigation_endpoint_reports_missing_anthropic_configuration():
    from backend.app.services.llm_provider import ClaudeInvestigationProvider

    provider = ClaudeInvestigationProvider(api_key=None, model="test-model")
    with pytest.raises(LLMConfigurationError):
        provider.generate("system", "user")

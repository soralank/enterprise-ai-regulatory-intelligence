import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, inspect, insert, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.schema import CreateSchema, DropSchema

from backend.agents.investigation_agent import InvestigationAgent
from backend.app.core.config import settings
from backend.app.schemas.investigation import (
    EvidenceDocument,
    EvidenceReference,
    InvestigationFindings,
    InvestigationResult,
)
from backend.app.schemas.transaction import TransactionInput
from backend.app.schemas.validation import (
    ValidationCode,
    ValidationException,
    ValidationSeverity,
)
from backend.app.services.investigation_repository import (
    GLOBAL_IDEMPOTENCY_SCOPE,
    IdempotencyKeyReuseError,
    InvestigationJobLeaseLost,
    InvestigationProviderCallBudgetExhausted,
    InvestigationJobRequestConflictError,
    InvestigationRepository,
    _investigation_job_idempotency_keys,
    _investigation_jobs,
    _investigation_items,
    _investigations,
    _message_errors,
    _messages,
    _metadata,
    _transaction_log,
)
from backend.app.services.llm_provider import LLMTransientError
from backend.tools.evidence_retrieval import EvidenceRetriever

ROOT = Path(__file__).resolve().parents[2]
JOB_MIGRATION_REVISION = "d3c42f9a17b6"
PRE_JOB_MIGRATION_REVISION = "b1ea8cacda13"


@pytest.fixture
def postgres_job_environment(monkeypatch):
    test_database_url = os.environ.get("INVESTIGATION_JOB_TEST_DATABASE_URL")
    if not test_database_url:
        pytest.skip(
            "Set INVESTIGATION_JOB_TEST_DATABASE_URL to run PostgreSQL job tests."
        )

    base_url = make_url(test_database_url)
    if base_url.get_backend_name() != "postgresql":
        pytest.fail("INVESTIGATION_JOB_TEST_DATABASE_URL must point to PostgreSQL.")
    if base_url.drivername in {"postgres", "postgresql"}:
        base_url = base_url.set(drivername="postgresql+psycopg")

    schema_name = f"investigation_job_test_{uuid4().hex}"
    schema_admin_engine = create_engine(base_url, pool_pre_ping=True)
    schema_url = None
    repository = None
    try:
        with schema_admin_engine.connect() as connection:
            server_version = connection.execute(
                text("SELECT current_setting('server_version_num')::integer")
            ).scalar_one()
        if not 170000 <= server_version < 180000:
            pytest.fail("Investigation job tests require PostgreSQL 17.")

        with schema_admin_engine.begin() as connection:
            connection.execute(CreateSchema(schema_name))

        query = dict(base_url.query)
        query["options"] = f"-csearch_path={schema_name},public"
        schema_url = str(base_url.set(query=query))
        base_schema_engine = create_engine(schema_url, pool_pre_ping=True)
        try:
            _metadata.create_all(
                base_schema_engine,
                tables=[
                    _messages,
                    _message_errors,
                    _transaction_log,
                    _investigations,
                    _investigation_items,
                ],
            )
        finally:
            base_schema_engine.dispose()

        with schema_admin_engine.begin() as connection:
            connection.execute(
                text(
                    f"""
                    CREATE TABLE "{schema_name}".alembic_version (
                        version_num VARCHAR(32) NOT NULL PRIMARY KEY
                    )
                    """
                )
            )
            connection.execute(
                text(
                    f"""
                    INSERT INTO "{schema_name}".alembic_version (version_num)
                    VALUES (:version_num)
                    """
                ),
                {"version_num": PRE_JOB_MIGRATION_REVISION},
            )

        monkeypatch.setattr(settings, "database_url", schema_url)
        alembic_config = Config(str(ROOT / "alembic.ini"))
        command.upgrade(alembic_config, JOB_MIGRATION_REVISION)
        repository = InvestigationRepository(schema_url)
        yield repository, schema_url, schema_name, alembic_config
    finally:
        if repository is not None:
            repository.close()
        with schema_admin_engine.begin() as connection:
            connection.execute(DropSchema(schema_name, cascade=True))
        schema_admin_engine.dispose()


def make_transaction() -> TransactionInput:
    return TransactionInput.model_validate(
        {
            "uti": str(uuid4()),
            "reporting_entity": "ENTITY-1",
            "counterparty_id": "CP-1",
            "other_counterparty_id": "CP-2",
            "responsible_submitting_entity": "ENTITY-1",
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


def make_exception() -> ValidationException:
    return ValidationException(
        exception_id=str(uuid4()),
        code=ValidationCode.NOTIONAL_NOT_POSITIVE,
        severity=ValidationSeverity.ERROR,
        field="notional_amount",
        message="Notional amount must be greater than zero.",
    )


def save_exception(repository: InvestigationRepository) -> tuple[str, int]:
    exception = make_exception()
    repository.save_exception(exception, make_transaction())
    with repository._engine.connect() as connection:
        message_error_id = connection.execute(
            select(_message_errors.c.id).where(
                _message_errors.c.exception_id == exception.exception_id
            )
        ).scalar_one()
    return exception.exception_id, message_error_id


def make_result(exception_id: str, investigation_id: str | None = None):
    return InvestigationResult(
        investigation_id=investigation_id or str(uuid4()),
        exception_id=exception_id,
        prompt_version="investigation-v1",
        findings=InvestigationFindings(
            likely_root_cause="The submitted value is non-positive.",
            analysis="The validator reports a notional amount below its minimum.",
            confidence=0.9,
            evidence_references=[
                EvidenceReference(
                    evidence_id="docs/requirements.md#fr-02",
                    relevance="The guidance requires positive notional.",
                )
            ],
            recommended_actions=["Confirm the source notional amount."],
            uncertainties=[],
        ),
        evidence=[
            EvidenceDocument(
                evidence_id="docs/requirements.md#fr-02",
                title="Positive notional",
                source_uri="docs/requirements.md#fr-02",
                excerpt="Notional amounts must be positive.",
            )
        ],
        created_at=datetime.now(timezone.utc),
    )


def submit_job(
    repository: InvestigationRepository,
    message_error_id: int,
    idempotency_key: str,
    *,
    request_options: dict[str, object] | None = None,
    max_attempts: int = 4,
):
    return repository.submit_investigation_job(
        message_error_id=message_error_id,
        idempotency_key=idempotency_key,
        prompt_version="investigation-v1",
        max_attempts=max_attempts,
        request_options=request_options,
    )


def test_concurrent_submissions_resolve_to_one_active_job(
    postgres_job_environment,
):
    repository, _, _, _ = postgres_job_environment
    _, message_error_id = save_exception(repository)
    submission_count = 8
    barrier = Barrier(submission_count)

    def submit(index: int):
        barrier.wait()
        return submit_job(repository, message_error_id, f"request-{index}")

    with ThreadPoolExecutor(max_workers=submission_count) as executor:
        submissions = list(executor.map(submit, range(submission_count)))

    assert len({submission.job.job_id for submission in submissions}) == 1
    assert sum(not submission.reused for submission in submissions) == 1
    assert {submission.job.status for submission in submissions} == {"QUEUED"}
    assert {submission.job.message_error_id for submission in submissions} == {
        message_error_id
    }

    with repository._engine.connect() as connection:
        assert connection.execute(
            select(func.count())
            .select_from(_investigation_jobs)
            .where(_investigation_jobs.c.message_error_id == message_error_id)
        ).scalar_one() == 1
        assert connection.execute(
            select(func.count())
            .select_from(_investigation_job_idempotency_keys)
        ).scalar_one() == submission_count
        assert {
            row[0]
            for row in connection.execute(
                select(_investigation_job_idempotency_keys.c.idempotency_scope)
            )
        } == {GLOBAL_IDEMPOTENCY_SCOPE}


def test_idempotency_replay_alias_and_new_key_rerun(postgres_job_environment):
    repository, _, _, _ = postgres_job_environment
    _, message_error_id = save_exception(repository)

    initial = submit_job(repository, message_error_id, "client-key-1")
    replay = submit_job(repository, message_error_id, "client-key-1")
    alias = submit_job(repository, message_error_id, "client-key-2")

    assert replay.reused
    assert alias.reused
    assert replay.job.job_id == initial.job.job_id == alias.job.job_id
    with pytest.raises(InvestigationJobRequestConflictError):
        submit_job(
            repository,
            message_error_id,
            "different-key",
            request_options={"mode": "different"},
        )
    with pytest.raises(IdempotencyKeyReuseError):
        submit_job(
            repository,
            message_error_id,
            "client-key-1",
            request_options={"mode": "different"},
        )

    claimed = repository.claim_investigation_jobs("worker-1", 1, 60)[0]
    failed = repository.retry_or_fail_investigation_job(
        job_id=claimed.job_id,
        worker_id="worker-1",
        fencing_token=claimed.fencing_token,
        error_code="TEST_TERMINAL_FAILURE",
        error_message="Permanent test failure.",
        retryable=False,
        retry_delay_seconds=0,
    )
    assert failed.status == "FAILED"

    old_key_replay = submit_job(repository, message_error_id, "client-key-1")
    rerun = submit_job(repository, message_error_id, "client-key-3")
    assert old_key_replay.job.job_id == initial.job.job_id
    assert old_key_replay.job.status == "FAILED"
    assert rerun.job.job_id != initial.job.job_id
    assert rerun.job.status == "QUEUED"
    assert not rerun.reused


def test_partial_unique_index_blocks_second_active_job(postgres_job_environment):
    repository, _, _, _ = postgres_job_environment
    _, message_error_id = save_exception(repository)
    first = submit_job(repository, message_error_id, "first-key")
    fingerprint = first.job.request_fingerprint

    with pytest.raises(IntegrityError):
        with repository._engine.begin() as connection:
            connection.execute(
                insert(_investigation_jobs).values(
                    job_id=str(uuid4()),
                    message_error_id=message_error_id,
                    status="QUEUED",
                    request_fingerprint=fingerprint,
                    prompt_version="investigation-v1",
                    attempt_count=0,
                    max_attempts=4,
                    provider_calls_used=0,
                    available_at=func.clock_timestamp(),
                )
            )

    assert repository.get_investigation_job(first.job.job_id) is not None


def test_state_transitions_and_result_link_constraints(
    postgres_job_environment,
):
    repository, _, _, _ = postgres_job_environment
    exception_id, _ = save_exception(repository)
    persisted_result = make_result(exception_id)
    repository.save_investigation(persisted_result)
    _, message_error_id = save_exception(repository)
    _, invalid_link_message_error_id = save_exception(repository)
    submitted = submit_job(repository, message_error_id, "transition-key")

    with pytest.raises(IntegrityError):
        with repository._engine.begin() as connection:
            connection.execute(
                insert(_investigation_jobs).values(
                    job_id=str(uuid4()),
                    message_error_id=invalid_link_message_error_id,
                    status="QUEUED",
                    request_fingerprint=submitted.job.request_fingerprint,
                    prompt_version="investigation-v1",
                    attempt_count=0,
                    max_attempts=4,
                    provider_calls_used=0,
                    available_at=func.clock_timestamp(),
                    result_investigation_id=persisted_result.investigation_id,
                )
            )

    with pytest.raises(DBAPIError):
        with repository._engine.begin() as connection:
            connection.execute(
                update(_investigation_jobs)
                .where(_investigation_jobs.c.job_id == submitted.job.job_id)
                .values(
                    status="COMPLETED",
                    result_investigation_id=persisted_result.investigation_id,
                    finished_at=func.clock_timestamp(),
                )
            )

    assert repository.get_investigation_job(submitted.job.job_id).status == "QUEUED"


def test_job_state_checks_lease_heartbeat_and_fencing(
    postgres_job_environment,
):
    repository, _, _, _ = postgres_job_environment
    _, message_error_id = save_exception(repository)
    submitted = submit_job(
        repository,
        message_error_id,
        "lease-key",
    )
    _, invalid_state_message_error_id = save_exception(repository)

    with pytest.raises(IntegrityError):
        with repository._engine.begin() as connection:
            connection.execute(
                insert(_investigation_jobs).values(
                    job_id=str(uuid4()),
                    message_error_id=invalid_state_message_error_id,
                    status="RUNNING",
                    request_fingerprint=submitted.job.request_fingerprint,
                    prompt_version="investigation-v1",
                    attempt_count=1,
                    max_attempts=4,
                    provider_calls_used=0,
                    available_at=func.clock_timestamp(),
                    lease_owner=None,
                    lease_expires_at=None,
                    heartbeat_at=None,
                    fencing_token=1,
                )
            )

    claimed = repository.claim_investigation_jobs("worker-A", 1, 60)[0]
    assert claimed.status == "RUNNING"
    assert claimed.fencing_token == 1
    assert claimed.attempt_count == 1
    assert repository.heartbeat_investigation_job(
        claimed.job_id,
        "worker-A",
        claimed.fencing_token,
        60,
    )
    assert repository.reserve_investigation_provider_call(
        claimed.job_id,
        "worker-A",
        claimed.fencing_token,
    ) == 1

    with repository._engine.begin() as connection:
        connection.execute(
            text(
                """
                UPDATE eairi_investigation_jobs
                SET lease_expires_at = clock_timestamp() - INTERVAL '1 second'
                WHERE job_id = :job_id
                """
            ),
            {"job_id": claimed.job_id},
        )

    recovered = repository.recover_expired_investigation_jobs(0)
    assert len(recovered) == 1
    assert recovered[0].status == "RETRY_WAIT"
    assert recovered[0].lease_owner is None

    reclaimed = repository.claim_investigation_jobs("worker-B", 1, 60)[0]
    assert reclaimed.fencing_token == 2
    assert not repository.heartbeat_investigation_job(
        reclaimed.job_id,
        "worker-A",
        claimed.fencing_token,
        60,
    )
    assert repository.reserve_investigation_provider_call(
        reclaimed.job_id,
        "worker-B",
        reclaimed.fencing_token,
    ) == 2
    assert repository.reserve_investigation_provider_call(
        reclaimed.job_id,
        "worker-B",
        reclaimed.fencing_token,
    ) == 3
    with pytest.raises(InvestigationProviderCallBudgetExhausted):
        repository.reserve_investigation_provider_call(
            reclaimed.job_id,
            "worker-B",
            reclaimed.fencing_token,
        )

    failed = repository.retry_or_fail_investigation_job(
        reclaimed.job_id,
        "worker-B",
        reclaimed.fencing_token,
        "PROVIDER_BUDGET_EXHAUSTED",
        "No provider calls remain.",
        retryable=True,
        retry_delay_seconds=0,
    )
    assert failed.status == "FAILED"
    assert failed.provider_calls_used == failed.max_provider_calls


def test_provider_budget_is_shared_across_graph_and_job_retries(
    postgres_job_environment,
):
    repository, _, _, _ = postgres_job_environment
    exception_id, message_error_id = save_exception(repository)
    submitted = submit_job(
        repository,
        message_error_id,
        "shared-budget-key",
        max_attempts=4,
    )
    first_claim = repository.claim_investigation_jobs("worker-first", 1, 60)[0]
    assert repository.reserve_investigation_provider_call(
        first_claim.job_id,
        "worker-first",
        first_claim.fencing_token,
    ) == 1
    repository.retry_or_fail_investigation_job(
        first_claim.job_id,
        "worker-first",
        first_claim.fencing_token,
        "TRANSIENT_PROVIDER_FAILURE",
        "Transient provider failure.",
        retryable=True,
        retry_delay_seconds=0,
    )

    second_claim = repository.claim_investigation_jobs("worker-second", 1, 60)[0]

    class TransientProvider:
        calls = 0

        def generate(self, system_prompt: str, user_prompt: str) -> str:
            self.calls += 1
            raise LLMTransientError("Transient provider failure.")

    provider = TransientProvider()
    agent = InvestigationAgent(
        repository=repository,
        evidence_retriever=EvidenceRetriever(),
        llm_provider=provider,
        retry_delay_seconds=0,
    )
    with pytest.raises(InvestigationProviderCallBudgetExhausted):
        agent.investigate(exception_id, second_claim)

    current = repository.get_investigation_job(submitted.job.job_id)
    assert current is not None
    assert current.provider_calls_used == current.max_provider_calls == 3
    assert provider.calls == 2
    terminal = repository.retry_or_fail_investigation_job(
        second_claim.job_id,
        "worker-second",
        second_claim.fencing_token,
        "PROVIDER_BUDGET_EXHAUSTED",
        "No provider calls remain.",
        retryable=True,
        retry_delay_seconds=0,
    )
    assert terminal.status == "FAILED"


def test_job_completion_is_atomic_and_keeps_old_investigations(
    postgres_job_environment,
):
    repository, _, _, _ = postgres_job_environment
    exception_id, message_error_id = save_exception(repository)
    old_result = make_result(exception_id)
    repository.save_investigation(old_result)

    submission = submit_job(repository, message_error_id, "complete-key")
    claimed = repository.claim_investigation_jobs("worker-complete", 1, 60)[0]
    new_result = make_result(exception_id)
    completed = repository.complete_investigation_job(
        claimed.job_id,
        "worker-complete",
        claimed.fencing_token,
        new_result,
    )

    assert completed.status == "COMPLETED"
    assert completed.result_investigation_id == new_result.investigation_id
    assert repository.get_investigation(old_result.investigation_id) == old_result
    assert repository.get_investigation(new_result.investigation_id) == new_result
    assert repository.get_investigation_job(submission.job.job_id) == completed

    with repository._engine.connect() as connection:
        result_count = connection.execute(
            select(func.count())
            .select_from(_investigations)
            .where(_investigations.c.message_error_id == message_error_id)
        ).scalar_one()
    assert result_count == 2


def test_stale_worker_cannot_persist_result(postgres_job_environment):
    repository, _, _, _ = postgres_job_environment
    exception_id, message_error_id = save_exception(repository)
    submission = submit_job(repository, message_error_id, "stale-worker-key")
    claimed = repository.claim_investigation_jobs("worker-old", 1, 60)[0]
    with repository._engine.begin() as connection:
        connection.execute(
            text(
                """
                UPDATE eairi_investigation_jobs
                SET lease_expires_at = clock_timestamp() - INTERVAL '1 second'
                WHERE job_id = :job_id
                """
            ),
            {"job_id": claimed.job_id},
        )
    repository.recover_expired_investigation_jobs(0)
    repository.claim_investigation_jobs("worker-new", 1, 60)

    with pytest.raises(InvestigationJobLeaseLost):
        repository.complete_investigation_job(
            submission.job.job_id,
            "worker-old",
            claimed.fencing_token,
            make_result(exception_id),
        )
    with repository._engine.connect() as connection:
        assert connection.execute(
            select(func.count())
            .select_from(_investigations)
            .where(_investigations.c.message_error_id == message_error_id)
        ).scalar_one() == 0


def test_idempotency_key_ledger_cannot_be_deleted(postgres_job_environment):
    repository, _, _, _ = postgres_job_environment
    _, message_error_id = save_exception(repository)
    submission = submit_job(repository, message_error_id, "immutable-key")

    with pytest.raises(IntegrityError):
        with repository._engine.begin() as connection:
            connection.execute(
                insert(_investigation_job_idempotency_keys).values(
                    idempotency_scope="CLIENT_SUPPLIED",
                    idempotency_key="not-allowed",
                    request_fingerprint=submission.job.request_fingerprint,
                    job_id=submission.job.job_id,
                )
            )

    with pytest.raises(DBAPIError):
        with repository._engine.begin() as connection:
            connection.execute(
                text(
                    """
                    DELETE FROM eairi_investigation_job_idempotency_keys
                    WHERE idempotency_scope = :scope
                      AND idempotency_key = :key
                    """
                ),
                {"scope": GLOBAL_IDEMPOTENCY_SCOPE, "key": "immutable-key"},
            )


def test_alembic_upgrade_and_empty_downgrade_are_safe(
    postgres_job_environment,
):
    repository, _, schema_name, alembic_config = postgres_job_environment
    inspector = inspect(repository._engine)
    assert {
        "eairi_investigation_jobs",
        "eairi_investigation_job_idempotency_keys",
    }.issubset(set(inspector.get_table_names()))

    with repository._engine.connect() as connection:
        index_definition = connection.execute(
            text(
                """
                SELECT indexdef
                FROM pg_indexes
                WHERE indexname = 'uq_eairi_inv_job_one_active_per_error'
                  AND schemaname = :schema_name
                """
            ),
            {"schema_name": schema_name},
        ).scalar_one()
        assert "UNIQUE" in index_definition
        assert "QUEUED" in index_definition
        assert "RUNNING" in index_definition
        assert "RETRY_WAIT" in index_definition
        assert connection.execute(
            text(
                """
                SELECT count(*)
                FROM pg_trigger
                JOIN pg_class AS table_ref ON table_ref.oid = tgrelid
                JOIN pg_namespace AS schema_ref ON schema_ref.oid = table_ref.relnamespace
                WHERE tgname IN (
                    'trg_eairi_inv_job_update',
                    'trg_eairi_inv_job_key_fingerprint',
                    'trg_eairi_inv_job_key_immutable'
                )
                AND NOT tgisinternal
                AND schema_ref.nspname = :schema_name
                """
            ),
            {"schema_name": schema_name},
        ).scalar_one() == 3

    command.downgrade(alembic_config, PRE_JOB_MIGRATION_REVISION)
    remaining_tables = set(
        inspect(repository._engine).get_table_names(schema=schema_name)
    )
    assert "eairi_investigation_jobs" not in remaining_tables
    assert "eairi_investigation_job_idempotency_keys" not in remaining_tables
    assert inspect(repository._engine).has_table(
        "eairi_investigations", schema=schema_name
    ) or inspect(repository._engine).has_table(
        "eairi_investigations", schema="public"
    )


def test_alembic_downgrade_refuses_to_drop_job_history(
    postgres_job_environment,
):
    repository, _, _, alembic_config = postgres_job_environment
    _, message_error_id = save_exception(repository)
    submitted = submit_job(repository, message_error_id, "history-key")

    with pytest.raises(RuntimeError, match="history exists"):
        command.downgrade(alembic_config, PRE_JOB_MIGRATION_REVISION)

    retained = repository.get_investigation_job(submitted.job.job_id)
    assert retained is not None
    assert retained.status == "QUEUED"
    with repository._engine.connect() as connection:
        assert connection.execute(
            select(func.count())
            .select_from(_investigation_job_idempotency_keys)
        ).scalar_one() == 1

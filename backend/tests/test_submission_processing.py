import io
import os
import stat
import zipfile
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from backend.app.core.config import settings
from backend.app.main import app
from backend.app.services.auth_dependencies import get_current_user
from backend.app.services.authentication import AuthenticatedUser
from backend.app.services.investigation_repository import InvestigationRepository
from backend.app.services.submission_dependencies import (
    get_submission_processing_service,
)
from backend.app.services.submission_processing import SubmissionProcessingService
from backend.app.services.submission_repository import SubmissionRepository
from backend.app.services.submission_storage import SubmissionFileStore

ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]


@pytest.fixture
def submission_service(monkeypatch, tmp_path):
    database_url = os.environ.get("INVESTIGATION_JOB_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set INVESTIGATION_JOB_TEST_DATABASE_URL for submission PostgreSQL tests.")
    base_url = make_url(database_url)
    if base_url.get_backend_name() != "postgresql":
        pytest.fail("INVESTIGATION_JOB_TEST_DATABASE_URL must point to PostgreSQL.")
    if base_url.drivername in {"postgres", "postgresql"}:
        base_url = base_url.set(drivername="postgresql+psycopg")

    admin_engine = create_engine(base_url, pool_pre_ping=True)
    schema_name = f"submission_test_{uuid4().hex}"
    legacy_schema = f"eairi_legacy_test_{uuid4().hex}"
    schema_created = False
    legacy_schema_created = False
    submissions = None
    transactions = None
    try:
        with admin_engine.begin() as connection:
            connection.execute(CreateSchema(schema_name))
        schema_created = True
        query = dict(base_url.query)
        query["options"] = f"-csearch_path={schema_name},public"
        schema_url = str(base_url.set(query=query))
        monkeypatch.setattr(settings, "database_url", schema_url)

        alembic_config = Config(str(ROOT / "alembic.ini"))
        alembic_config.cmd_opts = SimpleNamespace(
            cmd=(command.upgrade, ["revision"], ["sql", "tag"])
        )
        alembic_config.attributes["eairi_test_legacy_schema"] = legacy_schema
        command.upgrade(alembic_config, "head")
        legacy_schema_created = True

        migration_engine = create_engine(schema_url, pool_pre_ping=True)
        try:
            with migration_engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO eairi_clients "
                        "(client_id, display_name, status) "
                        "VALUES ('submission-client', 'Submission Client', 'ACTIVE')"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO eairi_clients "
                        "(client_id, display_name, status) "
                        "VALUES ('submission-client-b', 'Submission Client B', 'ACTIVE')"
                    )
                )
        finally:
            migration_engine.dispose()

        submissions = SubmissionRepository(schema_url)
        transactions = InvestigationRepository(schema_url)
        service = SubmissionProcessingService(
            submissions=submissions,
            transactions=transactions,
            file_store=SubmissionFileStore(tmp_path / "private-submissions"),
        )
        yield service
    finally:
        try:
            if submissions is not None:
                submissions.close()
            if transactions is not None:
                transactions.close()
            if schema_created or legacy_schema_created:
                with admin_engine.begin() as connection:
                    if legacy_schema_created:
                        connection.execute(
                            DropSchema(
                                legacy_schema, cascade=True, if_exists=True
                            )
                        )
                    if schema_created:
                        connection.execute(DropSchema(schema_name, cascade=True))
        finally:
            admin_engine.dispose()


def test_csv_processing_persists_status_rows_errors_and_original(
    submission_service,
):
    source = (
        "uti,reporting_entity,counterparty_id,other_counterparty_id,"
        "responsible_submitting_entity,instrument_type,asset_class,"
        "trade_timestamp,settlement_date,notional_amount,currency,direction,"
        "source_system\n"
        "TXNVALID01,ENTITY-1,CP-1,CP-2,ENTITY-1,SWAP,IR,2026-12-01,"
        "2026-12-02,100,USD,BUY,PORTAL\n"
        "TXNINVALID01,ENTITY-1,CP-1,CP-2,ENTITY-1,SWAP,IR,2026-12-01,"
        "2026-12-02,0,USD,BUY,PORTAL\n"
        "TXNSCHEMA01,ENTITY-1,CP-1,CP-2,ENTITY-1,SWAP,IR,not-a-date,"
        "2026-12-02,100,USD,BUY,PORTAL\n"
    ).encode()

    result = submission_service.submit_bytes(
        client_id="submission-client",
        file_name="../client-upload.csv",
        content=source,
    )

    assert result["status"] == "COMPLETED"
    assert result["file_name"] == "client-upload.csv"
    assert result["total_rows"] == 3
    assert result["valid_rows"] == 1
    assert result["invalid_rows"] == 2
    assert result["item_count"] == 3
    assert [item["status"] for item in result["items"]] == [
        "VALID",
        "INVALID",
        "INVALID",
    ]
    assert result["items"][1]["errors"][0]["code"] == "NOTIONAL_NOT_POSITIVE"
    assert result["items"][2]["errors"][0]["code"].startswith("SCHEMA_")

    storage_path = submission_service._file_store.root / result["storage_key"]
    assert storage_path.read_bytes() == source
    assert stat.S_IMODE(storage_path.stat().st_mode) == 0o600

    with submission_service._transactions._engine.connect() as connection:
        assert connection.execute(
            text("SELECT count(*) FROM eairi_messages WHERE client_id = 'submission-client'")
        ).scalar_one() == 2
        assert connection.execute(
            text("SELECT count(*) FROM eairi_message_errors")
        ).scalar_one() == 1


def test_sftp_uses_the_same_processor_and_zip_parser(submission_service):
    transaction_csv = (
        "uti,reporting_entity,counterparty_id,other_counterparty_id,"
        "responsible_submitting_entity,instrument_type,asset_class,"
        "trade_timestamp,settlement_date,notional_amount,currency,direction,"
        "source_system\n"
        "SFTPVALID01,ENTITY-1,CP-1,CP-2,ENTITY-1,SWAP,IR,2026-12-01,"
        "2026-12-02,100,USD,BUY,SFTP\n"
    ).encode()
    archive_buffer = io.BytesIO()
    with zipfile.ZipFile(archive_buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("incoming/transactions.csv", transaction_csv)

    result = submission_service.submit_from_sftp(
        client_id="submission-client",
        file_name="batch.zip",
        content=archive_buffer.getvalue(),
    )
    assert result["source_channel"] == "SFTP"
    assert result["status"] == "COMPLETED"
    assert result["valid_rows"] == 1


def test_unsafe_zip_path_is_recorded_as_failed_submission(submission_service):
    archive_buffer = io.BytesIO()
    with zipfile.ZipFile(archive_buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("../escape.csv", "uti\nNOTUSED\n")

    result = submission_service.submit_bytes(
        client_id="submission-client",
        file_name="unsafe.zip",
        content=archive_buffer.getvalue(),
    )
    assert result["status"] == "FAILED"
    assert "unsafe path" in result["error_message"].lower()
    assert result["submission_id"]


def test_submission_routes_isolate_clients_and_allow_platform_admin(
    submission_service,
):
    csv_header = (
        "uti,reporting_entity,counterparty_id,other_counterparty_id,"
        "responsible_submitting_entity,instrument_type,asset_class,"
        "trade_timestamp,settlement_date,notional_amount,currency,direction,"
        "source_system\n"
    )

    def submit(client_id: str, uti: str) -> dict:
        content = (
            csv_header
            + f"{uti},ENTITY-1,CP-1,CP-2,ENTITY-1,SWAP,IR,2026-12-01,"
            + "2026-12-02,100,USD,BUY,PORTAL\n"
        ).encode()
        return submission_service.submit_bytes(
            client_id=client_id,
            file_name=f"{uti}.csv",
            content=content,
        )

    submission_a = submit("submission-client", "TENANTCHECKA1")
    submission_b = submit("submission-client-b", "TENANTCHECKB1")
    current_user = AuthenticatedUser(
        user_id="submission-user-a",
        email="a@example.test",
        role="CLIENT_USER",
        client_id="submission-client",
        client_name="Submission Client",
    )
    app.dependency_overrides[get_current_user] = lambda: current_user
    app.dependency_overrides[get_submission_processing_service] = (
        lambda: submission_service
    )
    try:
        client = TestClient(app)
        own_list = client.get("/api/v1/submissions")
        cross_client_detail = client.get(
            f"/api/v1/submissions/{submission_b['submission_id']}"
        )
        assert own_list.status_code == 200
        assert own_list.json()["total_count"] == 1
        assert own_list.json()["items"][0]["submission_id"] == submission_a[
            "submission_id"
        ]
        assert cross_client_detail.status_code == 404

        current_user = AuthenticatedUser(
            user_id="submission-admin",
            email="admin@example.test",
            role="PLATFORM_ADMIN",
            client_id="platform",
            client_name="Platform Administrators",
        )
        admin_list = client.get("/api/v1/submissions")
        admin_detail = client.get(
            f"/api/v1/submissions/{submission_b['submission_id']}"
        )
        assert admin_list.status_code == 200
        assert admin_list.json()["total_count"] == 2
        assert admin_detail.status_code == 200
        assert admin_detail.json()["client_id"] == "submission-client-b"
    finally:
        app.dependency_overrides.pop(get_submission_processing_service, None)
        app.dependency_overrides.pop(get_current_user, None)

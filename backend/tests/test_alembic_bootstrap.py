import os
from argparse import Namespace
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from backend.app.core.config import settings
from backend.scripts.prepare_legacy_submission_schema import (
    prepare_legacy_submission_schema,
)

ROOT = Path(__file__).resolve().parents[2]
HEAD_REVISION = "58b6a2d9f410"
PRE_VALIDATION_REVISION = "d3c42f9a17b6"
LEGACY_CORE_TABLES = {
    "eairi_messages",
    "eairi_message_errors",
    "eairi_transaction_log",
    "eairi_investigations",
    "eairi_investigation_items",
}
LEGACY_SUBMISSION_TABLES = {
    "eairi_submissions",
    "eairi_submission_files",
    "eairi_submission_jobs",
    "eairi_submission_records",
    "eairi_submission_events",
}


def _create_independent_legacy_submission_fixture(connection, schema_name: str):
    quote = connection.dialect.identifier_preparer.quote
    schema = quote(schema_name)

    statements = (
        f"""
        CREATE TABLE {schema}.eairi_submissions (
            submission_id VARCHAR(36) NOT NULL,
            client_id VARCHAR(36) NOT NULL,
            session_id VARCHAR(36) NOT NULL,
            channel VARCHAR(12) NOT NULL,
            client_submission_ref VARCHAR(255),
            idempotency_key VARCHAR(255) NOT NULL,
            request_fingerprint VARCHAR(64) NOT NULL,
            status VARCHAR(24) NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            queued_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ,
            CONSTRAINT eairi_submissions_pkey PRIMARY KEY (submission_id),
            CONSTRAINT eairi_submissions_client_id_submission_id_key
                UNIQUE (client_id, submission_id),
            CONSTRAINT eairi_submissions_client_id_idempotency_key_key
                UNIQUE (client_id, idempotency_key),
            CONSTRAINT eairi_submissions_session_id_client_id_fkey
                FOREIGN KEY (session_id, client_id)
                REFERENCES {schema}.eairi_auth_sessions(session_id, client_id)
                ON DELETE RESTRICT,
            CONSTRAINT eairi_submissions_channel_check
                CHECK (channel IN ('PORTAL', 'API', 'SFTP')),
            CONSTRAINT eairi_submissions_status_check
                CHECK (status IN ('AWAITING_UPLOAD', 'QUEUED', 'PROCESSING',
                    'RETRY_WAIT', 'COMPLETED', 'PARTIALLY_COMPLETED', 'REJECTED',
                    'FAILED', 'CANCELLED')),
            CONSTRAINT eairi_submissions_request_fingerprint_check
                CHECK (length(request_fingerprint) = 64),
            CONSTRAINT eairi_submissions_check
                CHECK (((status IN ('COMPLETED', 'PARTIALLY_COMPLETED', 'REJECTED',
                    'FAILED', 'CANCELLED') AND finished_at IS NOT NULL) OR
                    (status NOT IN ('COMPLETED', 'PARTIALLY_COMPLETED', 'REJECTED',
                    'FAILED', 'CANCELLED') AND finished_at IS NULL)))
        )
        """,
        f"""
        CREATE TABLE {schema}.eairi_submission_files (
            submission_file_id VARCHAR(36) NOT NULL,
            client_id VARCHAR(36) NOT NULL,
            submission_id VARCHAR(36) NOT NULL,
            parent_file_id VARCHAR(36),
            original_filename TEXT NOT NULL,
            archive_entry_path TEXT,
            object_key TEXT NOT NULL,
            object_version TEXT,
            expected_sha256 VARCHAR(64) NOT NULL,
            verified_sha256 VARCHAR(64),
            expected_size_bytes BIGINT NOT NULL,
            stored_size_bytes BIGINT,
            detected_format VARCHAR(8),
            status VARCHAR(16) NOT NULL,
            error_code VARCHAR(100),
            error_message TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT eairi_submission_files_pkey
                PRIMARY KEY (submission_file_id),
            CONSTRAINT eairi_submission_files_object_key_key UNIQUE (object_key),
            CONSTRAINT eairi_submission_files_client_id_submission_id_submission_f_key
                UNIQUE (client_id, submission_id, submission_file_id),
            CONSTRAINT eairi_submission_files_submission_id_submission_file_id_key
                UNIQUE (submission_id, submission_file_id),
            CONSTRAINT eairi_submission_files_client_id_submission_id_fkey
                FOREIGN KEY (client_id, submission_id)
                REFERENCES {schema}.eairi_submissions(client_id, submission_id)
                ON DELETE RESTRICT,
            CONSTRAINT eairi_submission_files_client_id_submission_id_parent_file_fkey
                FOREIGN KEY (client_id, submission_id, parent_file_id)
                REFERENCES {schema}.eairi_submission_files
                    (client_id, submission_id, submission_file_id)
                ON DELETE RESTRICT,
            CONSTRAINT eairi_submission_files_check
                CHECK ((parent_file_id IS NULL AND archive_entry_path IS NULL) OR
                    (parent_file_id IS NOT NULL AND archive_entry_path IS NOT NULL)),
            CONSTRAINT eairi_submission_files_check1
                CHECK (status NOT IN ('STORED', 'SCANNING', 'EXTRACTING', 'PARSING',
                    'COMPLETED', 'PARTIAL') OR (object_version IS NOT NULL AND
                    verified_sha256 = expected_sha256 AND
                    stored_size_bytes = expected_size_bytes)),
            CONSTRAINT eairi_submission_files_detected_format_check
                CHECK (detected_format IN ('CSV', 'XML', 'ZIP')),
            CONSTRAINT eairi_submission_files_expected_sha256_check
                CHECK (length(expected_sha256) = 64),
            CONSTRAINT eairi_submission_files_expected_size_bytes_check
                CHECK (expected_size_bytes > 0),
            CONSTRAINT eairi_submission_files_status_check
                CHECK (status IN ('PENDING_UPLOAD', 'STORED', 'SCANNING',
                    'EXTRACTING', 'PARSING', 'COMPLETED', 'PARTIAL', 'REJECTED',
                    'FAILED'))
        )
        """,
        f"""
        CREATE TABLE {schema}.eairi_submission_jobs (
            job_id VARCHAR(36) NOT NULL,
            client_id VARCHAR(36) NOT NULL,
            submission_id VARCHAR(36) NOT NULL,
            status VARCHAR(16) NOT NULL DEFAULT 'QUEUED',
            attempt_count INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL,
            available_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            lease_owner VARCHAR(128),
            lease_expires_at TIMESTAMPTZ,
            heartbeat_at TIMESTAMPTZ,
            fencing_token BIGINT NOT NULL DEFAULT 0,
            checkpoint_file_id VARCHAR(36),
            checkpoint_record_no BIGINT,
            started_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ,
            last_error_code VARCHAR(100),
            last_error_message TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT eairi_submission_jobs_pkey PRIMARY KEY (job_id),
            CONSTRAINT eairi_submission_jobs_submission_id_key UNIQUE (submission_id),
            CONSTRAINT uq_eairi_submission_job_event_ref
                UNIQUE (client_id, submission_id, job_id),
            CONSTRAINT uq_submission_job_client_submission
                UNIQUE (job_id, client_id, submission_id),
            CONSTRAINT eairi_submission_jobs_client_id_submission_id_fkey
                FOREIGN KEY (client_id, submission_id)
                REFERENCES {schema}.eairi_submissions(client_id, submission_id)
                ON DELETE RESTRICT,
            CONSTRAINT eairi_submission_jobs_submission_id_checkpoint_file_id_fkey
                FOREIGN KEY (submission_id, checkpoint_file_id)
                REFERENCES {schema}.eairi_submission_files
                    (submission_id, submission_file_id)
                ON DELETE RESTRICT,
            CONSTRAINT eairi_submission_jobs_check
                CHECK (attempt_count >= 0 AND attempt_count <= max_attempts),
            CONSTRAINT eairi_submission_jobs_check1
                CHECK (((status = 'QUEUED' AND attempt_count = 0 AND
                    lease_owner IS NULL AND lease_expires_at IS NULL AND
                    heartbeat_at IS NULL AND finished_at IS NULL) OR
                    (status = 'RUNNING' AND attempt_count > 0 AND
                    lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL AND
                    heartbeat_at IS NOT NULL AND finished_at IS NULL) OR
                    (status = 'RETRY_WAIT' AND attempt_count > 0 AND
                    lease_owner IS NULL AND lease_expires_at IS NULL AND
                    heartbeat_at IS NULL AND finished_at IS NULL AND
                    last_error_code IS NOT NULL) OR
                    (status IN ('COMPLETED', 'FAILED', 'CANCELLED') AND
                    lease_owner IS NULL AND lease_expires_at IS NULL AND
                    heartbeat_at IS NULL AND finished_at IS NOT NULL))),
            CONSTRAINT eairi_submission_jobs_fencing_token_check
                CHECK (fencing_token >= 0),
            CONSTRAINT eairi_submission_jobs_max_attempts_check
                CHECK (max_attempts > 0),
            CONSTRAINT eairi_submission_jobs_status_check
                CHECK (status IN ('QUEUED', 'RUNNING', 'RETRY_WAIT', 'COMPLETED',
                    'FAILED', 'CANCELLED'))
        )
        """,
        f"""
        CREATE TABLE {schema}.eairi_submission_records (
            submission_record_id VARCHAR(36) NOT NULL,
            client_id VARCHAR(36) NOT NULL,
            submission_id VARCHAR(36) NOT NULL,
            submission_file_id VARCHAR(36) NOT NULL,
            source_record_number BIGINT NOT NULL,
            source_locator TEXT NOT NULL,
            raw_record_sha256 VARCHAR(64) NOT NULL,
            record_fingerprint VARCHAR(64),
            status VARCHAR(16) NOT NULL,
            canonical_payload JSONB,
            message_id INTEGER,
            validation_status VARCHAR(8),
            parse_error_code VARCHAR(100),
            parse_error_message TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT eairi_submission_records_pkey
                PRIMARY KEY (submission_record_id),
            CONSTRAINT eairi_submission_records_message_id_key UNIQUE (message_id),
            CONSTRAINT eairi_submission_records_submission_file_id_source_record_n_key
                UNIQUE (submission_file_id, source_record_number),
            CONSTRAINT eairi_submission_records_client_id_submission_id_submissio_fkey
                FOREIGN KEY (client_id, submission_id, submission_file_id)
                REFERENCES {schema}.eairi_submission_files
                    (client_id, submission_id, submission_file_id)
                ON DELETE RESTRICT,
            CONSTRAINT eairi_submission_records_message_id_fkey
                FOREIGN KEY (message_id) REFERENCES {schema}.eairi_messages(id)
                ON DELETE RESTRICT,
            CONSTRAINT eairi_submission_records_check
                CHECK (((status = 'PARSED' AND canonical_payload IS NOT NULL AND
                    message_id IS NULL AND validation_status IS NULL AND
                    parse_error_code IS NULL) OR (status = 'PARSE_FAILED' AND
                    canonical_payload IS NULL AND message_id IS NULL AND
                    validation_status IS NULL AND parse_error_code IS NOT NULL) OR
                    (status = 'VALIDATED' AND canonical_payload IS NULL AND
                    message_id IS NOT NULL AND validation_status IS NOT NULL AND
                    parse_error_code IS NULL))),
            CONSTRAINT eairi_submission_records_raw_record_sha256_check
                CHECK (length(raw_record_sha256) = 64),
            CONSTRAINT eairi_submission_records_source_record_number_check
                CHECK (source_record_number > 0),
            CONSTRAINT eairi_submission_records_status_check
                CHECK (status IN ('PARSED', 'PARSE_FAILED', 'VALIDATED')),
            CONSTRAINT eairi_submission_records_validation_status_check
                CHECK (validation_status IN ('VALID', 'INVALID'))
        )
        """,
        f"""
        CREATE TABLE {schema}.eairi_submission_events (
            event_id BIGINT GENERATED ALWAYS AS IDENTITY
                (START WITH 1 INCREMENT BY 1) NOT NULL,
            client_id VARCHAR(36) NOT NULL,
            submission_id VARCHAR(36) NOT NULL,
            submission_file_id VARCHAR(36),
            job_id VARCHAR(36),
            actor_session_id VARCHAR(36),
            actor_type VARCHAR(12) NOT NULL,
            event_type VARCHAR(64) NOT NULL,
            from_status VARCHAR(24),
            to_status VARCHAR(24),
            error_code VARCHAR(100),
            details JSONB NOT NULL DEFAULT '{{}}'::jsonb,
            occurred_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT eairi_submission_events_pkey PRIMARY KEY (event_id),
            CONSTRAINT eairi_submission_events_actor_session_id_client_id_fkey
                FOREIGN KEY (actor_session_id, client_id)
                REFERENCES {schema}.eairi_auth_sessions(session_id, client_id)
                ON DELETE RESTRICT,
            CONSTRAINT eairi_submission_events_client_id_submission_id_fkey
                FOREIGN KEY (client_id, submission_id)
                REFERENCES {schema}.eairi_submissions(client_id, submission_id)
                ON DELETE RESTRICT,
            CONSTRAINT eairi_submission_events_client_id_submission_id_job_id_fkey
                FOREIGN KEY (client_id, submission_id, job_id)
                REFERENCES {schema}.eairi_submission_jobs
                    (client_id, submission_id, job_id)
                ON DELETE RESTRICT,
            CONSTRAINT eairi_submission_events_client_id_submission_id_submission_fkey
                FOREIGN KEY (client_id, submission_id, submission_file_id)
                REFERENCES {schema}.eairi_submission_files
                    (client_id, submission_id, submission_file_id)
                ON DELETE RESTRICT,
            CONSTRAINT eairi_submission_events_actor_type_check
                CHECK (actor_type IN ('USER', 'CLIENT', 'WORKER', 'SYSTEM'))
        )
        """,
        f"""
        CREATE INDEX ix_eairi_submission_client_created
            ON {schema}.eairi_submissions (client_id, created_at DESC)
        """,
        f"""
        CREATE UNIQUE INDEX uq_eairi_submission_client_ref
            ON {schema}.eairi_submissions (client_id, client_submission_ref)
            WHERE client_submission_ref IS NOT NULL
        """,
        f"""
        CREATE INDEX ix_eairi_submission_job_claimable
            ON {schema}.eairi_submission_jobs (available_at, created_at, job_id)
            WHERE status IN ('QUEUED', 'RETRY_WAIT')
        """,
        f"""
        CREATE INDEX ix_eairi_submission_job_expired_lease
            ON {schema}.eairi_submission_jobs (lease_expires_at)
            WHERE status = 'RUNNING'
        """,
        f"""
        CREATE INDEX ix_eairi_submission_event_history
            ON {schema}.eairi_submission_events (submission_id, event_id)
        """,
    )
    for statement in statements:
        connection.execute(text(statement))


def _foreign_key_target_schema(
    connection, table_schema: str, table_name: str, constraint_name: str
) -> str:
    return connection.execute(
        text("""
            SELECT target_namespace.nspname
            FROM pg_constraint AS foreign_key
            JOIN pg_class AS target_table
              ON target_table.oid = foreign_key.confrelid
            JOIN pg_namespace AS target_namespace
              ON target_namespace.oid = target_table.relnamespace
            WHERE foreign_key.conrelid = CAST(:table_name AS regclass)
              AND foreign_key.conname = :constraint_name
              AND foreign_key.contype = 'f'
        """),
        {
            "table_name": f"{table_schema}.{table_name}",
            "constraint_name": constraint_name,
        },
    ).scalar_one()


@pytest.fixture
def empty_postgres_schema(monkeypatch):
    test_database_url = os.environ.get("INVESTIGATION_JOB_TEST_DATABASE_URL")
    if not test_database_url:
        pytest.skip(
            "Set INVESTIGATION_JOB_TEST_DATABASE_URL to run PostgreSQL migration tests."
        )

    base_url = make_url(test_database_url)
    if base_url.get_backend_name() != "postgresql":
        pytest.fail("INVESTIGATION_JOB_TEST_DATABASE_URL must point to PostgreSQL.")
    if base_url.drivername in {"postgres", "postgresql"}:
        base_url = base_url.set(drivername="postgresql+psycopg")

    schema_name = f"alembic_bootstrap_test_{uuid4().hex}"
    legacy_schema = f"eairi_legacy_test_{uuid4().hex}"
    admin_engine = create_engine(base_url, pool_pre_ping=True)
    with admin_engine.connect() as connection:
        server_version = connection.execute(
            text("SELECT current_setting('server_version_num')::integer")
        ).scalar_one()
        vector_installed = connection.execute(
            text(
                "SELECT EXISTS ("
                "SELECT 1 FROM pg_extension WHERE extname = 'vector'"
                ")"
            )
        ).scalar_one()
    if not 170000 <= server_version < 180000:
        admin_engine.dispose()
        pytest.fail("Migration tests require PostgreSQL 17.")
    if not vector_installed:
        admin_engine.dispose()
        pytest.skip("Install pgvector before running clean migration tests.")
    try:
        with admin_engine.begin() as connection:
            connection.execute(CreateSchema(schema_name))

        query = dict(base_url.query)
        query["options"] = f"-csearch_path={schema_name},public"
        schema_url = str(base_url.set(query=query))
        monkeypatch.setattr(settings, "database_url", schema_url)

        alembic_config = Config(str(ROOT / "alembic.ini"))
        alembic_config.cmd_opts = Namespace(
            cmd=(command.upgrade, ["revision"], ["sql", "tag"])
        )
        alembic_config.attributes["eairi_test_legacy_schema"] = legacy_schema
        yield admin_engine, schema_url, schema_name, legacy_schema, alembic_config
    finally:
        with admin_engine.begin() as connection:
            connection.execute(
                DropSchema(legacy_schema, cascade=True, if_exists=True)
            )
            connection.execute(
                DropSchema(schema_name, cascade=True, if_exists=True)
            )
        admin_engine.dispose()


def test_clean_schema_upgrades_to_head(empty_postgres_schema):
    _admin_engine, schema_url, schema_name, legacy_schema, alembic_config = (
        empty_postgres_schema
    )
    command.upgrade(alembic_config, PRE_VALIDATION_REVISION)
    command.upgrade(alembic_config, "head")

    engine = create_engine(schema_url)
    try:
        inspector = inspect(engine)
        table_names = set(inspector.get_table_names(schema=schema_name))
        assert LEGACY_CORE_TABLES <= table_names
        assert {
            "eairi_knowledge_documents",
            "eairi_knowledge_chunks",
            "eairi_retrieval_evaluations",
            "eairi_investigation_jobs",
            "eairi_investigation_job_idempotency_keys",
            "eairi_transaction_submissions",
            "eairi_transaction_submission_items",
        } <= table_names
        assert {
            "eairi_clients",
            "eairi_auth_users",
            "eairi_client_memberships",
            "eairi_client_credentials",
            "eairi_auth_sessions",
        } <= table_names
        assert not LEGACY_SUBMISSION_TABLES & table_names
        assert not {
            f"eairi_legacy_{name.removeprefix('eairi_')}"
            for name in LEGACY_SUBMISSION_TABLES
        } & table_names
        assert LEGACY_SUBMISSION_TABLES <= set(
            inspector.get_table_names(schema=legacy_schema)
        )
        assert "client_id" in {
            column["name"]
            for column in inspector.get_columns("eairi_messages", schema=schema_name)
        }
        assert "eairi_transaction_current" in inspector.get_view_names(
            schema=schema_name
        )

        with engine.connect() as connection:
            current_revision = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
            extension_installed = connection.execute(
                text(
                    "SELECT EXISTS ("
                    "SELECT 1 FROM pg_extension WHERE extname = 'vector'"
                    ")"
                )
            ).scalar_one()
        assert current_revision == HEAD_REVISION
        assert extension_installed

        command.downgrade(alembic_config, "31a7c4e8d2f1")
        remaining_tables = set(inspect(engine).get_table_names(schema=schema_name))
        assert "eairi_transaction_submissions" not in remaining_tables
        assert "eairi_transaction_submission_items" not in remaining_tables
        assert LEGACY_SUBMISSION_TABLES <= set(
            inspect(engine).get_table_names(schema=legacy_schema)
        )
        assert not any(
            name.startswith("eairi_legacy_expected_")
            for name in inspect(engine).get_schema_names()
        )
    finally:
        engine.dispose()


def test_submission_downgrade_refuses_to_delete_new_submission_data(
    empty_postgres_schema,
):
    admin_engine, schema_url, _schema_name, _legacy_schema, alembic_config = (
        empty_postgres_schema
    )
    command.upgrade(alembic_config, "head")
    engine = create_engine(schema_url)
    try:
        with engine.begin() as connection:
            connection.execute(text("""
                INSERT INTO eairi_clients (client_id, display_name)
                VALUES ('downgrade-client', 'Downgrade Client')
            """))
            connection.execute(text("""
                INSERT INTO eairi_transaction_submissions
                    (submission_id, client_id, source_channel, file_name,
                     file_format, storage_key, sha256, byte_size)
                VALUES ('submission-keep', 'downgrade-client', 'WEB_PORTAL',
                        'keep.csv', 'CSV', 'submission-keep.csv', repeat('a', 64), 12)
            """))

        with pytest.raises(RuntimeError, match="cannot be downgraded while"):
            command.downgrade(alembic_config, "31a7c4e8d2f1")

        with engine.connect() as connection:
            assert connection.execute(
                text("SELECT count(*) FROM eairi_transaction_submissions")
            ).scalar_one() == 1
            assert connection.execute(
                text("SELECT count(*) FROM alembic_version")
            ).scalar_one() == 1
            assert connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one() == HEAD_REVISION
    finally:
        engine.dispose()


def test_upgrade_refuses_unversioned_partial_schema(
    empty_postgres_schema,
):
    admin_engine, _schema_url, schema_name, _legacy_schema, alembic_config = (
        empty_postgres_schema
    )
    with admin_engine.begin() as connection:
        connection.execute(
            text(
                f'CREATE TABLE "{schema_name}".eairi_messages '
                "(id integer PRIMARY KEY)"
            )
        )

    with pytest.raises(RuntimeError, match="unversioned, non-empty"):
        command.upgrade(alembic_config, "head")


def test_revision_58_rejects_partial_legacy_family_without_creating_another(
    empty_postgres_schema,
):
    admin_engine, schema_url, _schema_name, legacy_schema, alembic_config = (
        empty_postgres_schema
    )
    command.upgrade(alembic_config, "47c1d9a28e63")
    quoted_legacy_schema = admin_engine.dialect.identifier_preparer.quote(
        legacy_schema
    )
    with admin_engine.begin() as connection:
        connection.execute(text(f"CREATE SCHEMA {quoted_legacy_schema}"))
        connection.execute(text(f"""
            CREATE TABLE {quoted_legacy_schema}.eairi_submissions (
                submission_id VARCHAR(36) PRIMARY KEY
            )
        """))

    with pytest.raises(RuntimeError, match="Expected either none or all five"):
        command.upgrade(alembic_config, "head")

    engine = create_engine(schema_url)
    try:
        with engine.connect() as connection:
            assert connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one() == "47c1d9a28e63"
            assert connection.execute(text("""
                SELECT count(*)
                FROM information_schema.tables
                WHERE table_schema = :legacy_schema
                  AND table_type = 'BASE TABLE'
            """), {"legacy_schema": legacy_schema}).scalar_one() == 1
            assert connection.execute(text("""
                SELECT to_regclass('eairi_transaction_submissions') IS NULL
            """)).scalar_one()
    finally:
        engine.dispose()


def test_upgrade_rejects_timezone_naive_auth_timestamps_without_converting_data(
    empty_postgres_schema,
):
    admin_engine, schema_url, schema_name, _legacy_schema, alembic_config = (
        empty_postgres_schema
    )
    command.upgrade(alembic_config, "47c1d9a28e63")

    with admin_engine.begin() as connection:
        connection.execute(text(f"""
            INSERT INTO "{schema_name}".eairi_clients
                (client_id, display_name)
            VALUES ('timestamp-client', 'Timestamp Client')
        """))
        connection.execute(text(f"""
            INSERT INTO "{schema_name}".eairi_auth_users
                (user_id, issuer, subject)
            VALUES ('timestamp-user', 'local', 'timestamp@example.test')
        """))
        connection.execute(text(f"""
            INSERT INTO "{schema_name}".eairi_auth_sessions
                (session_id, client_id, user_id, auth_method,
                 session_token_hash, issued_at, expires_at)
            VALUES ('timestamp-session', 'timestamp-client', 'timestamp-user',
                    'PASSWORD', decode(repeat('cd', 32), 'hex'),
                    TIMESTAMPTZ '2026-10-25 01:30:00+00',
                    TIMESTAMPTZ '2099-10-25 13:30:00+00'),
                   ('timestamp-expired-session', 'timestamp-client',
                    'timestamp-user', 'PASSWORD',
                    decode(repeat('ef', 32), 'hex'),
                    TIMESTAMPTZ '2000-10-25 01:30:00+00',
                    TIMESTAMPTZ '2000-10-25 13:30:00+00')
        """))
        connection.execute(text(f"""
            ALTER TABLE "{schema_name}".eairi_auth_sessions
            ALTER COLUMN issued_at TYPE TIMESTAMP WITHOUT TIME ZONE
            USING issued_at AT TIME ZONE 'UTC'
        """))
        connection.execute(text(f"""
            ALTER TABLE "{schema_name}".eairi_auth_sessions
            ALTER COLUMN expires_at TYPE TIMESTAMP WITHOUT TIME ZONE
            USING expires_at AT TIME ZONE 'UTC'
        """))
        expiry_state_before = dict(connection.execute(text(f"""
            SELECT session_id, expires_at > CURRENT_TIMESTAMP
            FROM "{schema_name}".eairi_auth_sessions
        """)).all())
        assert expiry_state_before == {
            "timestamp-session": True,
            "timestamp-expired-session": False,
        }

    engine = create_engine(schema_url)
    try:
        with pytest.raises(
            RuntimeError,
            match="Cannot safely migrate timezone-naive authentication timestamp "
            "eairi_auth_sessions.issued_at",
        ):
            command.upgrade(alembic_config, "head")

        with engine.connect() as connection:
            assert connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one() == "47c1d9a28e63"
            assert connection.execute(text("""
                SELECT data_type
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = 'eairi_auth_sessions'
                  AND column_name = 'issued_at'
            """)).scalar_one() == "timestamp without time zone"
            assert connection.execute(text("""
                SELECT issued_at
                FROM eairi_auth_sessions
                WHERE session_id = 'timestamp-session'
            """)).scalar_one().isoformat(sep=" ") == "2026-10-25 01:30:00"
            assert connection.execute(text("""
                SELECT expires_at > CURRENT_TIMESTAMP
                FROM eairi_auth_sessions
                WHERE session_id = 'timestamp-session'
            """)).scalar_one() is True
            assert dict(connection.execute(text("""
                SELECT session_id, expires_at > CURRENT_TIMESTAMP
                FROM eairi_auth_sessions
            """)).all()) == expiry_state_before
            assert connection.execute(text("""
                SELECT data_type
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = 'eairi_auth_sessions'
                  AND column_name = 'expires_at'
            """)).scalar_one() == "timestamp without time zone"
            assert connection.execute(text("""
                SELECT to_regclass('eairi_submissions') IS NOT NULL
                   AND to_regclass('eairi_transaction_submissions') IS NULL
            """)).scalar_one()
    finally:
        engine.dispose()


def test_existing_auth_schema_upgrades_without_losing_client_records(
    empty_postgres_schema, capsys,
):
    admin_engine, schema_url, schema_name, legacy_schema, alembic_config = (
        empty_postgres_schema
    )
    command.upgrade(alembic_config, "8fc14a74b203")

    with admin_engine.begin() as connection:
        connection.execute(text(f"""
            CREATE TABLE "{schema_name}".eairi_clients (
                client_id VARCHAR(36) PRIMARY KEY,
                display_name TEXT NOT NULL,
                status VARCHAR(12) NOT NULL
                    CHECK (status IN ('ACTIVE', 'DISABLED')),
                created_at TIMESTAMPTZ NOT NULL
            )
        """))
        connection.execute(text(f"""
            CREATE TABLE "{schema_name}".eairi_auth_users (
                user_id VARCHAR(36) PRIMARY KEY,
                issuer TEXT NOT NULL,
                subject TEXT NOT NULL,
                status VARCHAR(12) NOT NULL
                    CHECK (status IN ('ACTIVE', 'DISABLED')),
                created_at TIMESTAMPTZ NOT NULL,
                UNIQUE (issuer, subject)
            )
        """))
        connection.execute(text(f"""
            CREATE TABLE "{schema_name}".eairi_client_memberships (
                client_id VARCHAR(36) NOT NULL
                    REFERENCES "{schema_name}".eairi_clients(client_id)
                    ON DELETE RESTRICT,
                user_id VARCHAR(36) NOT NULL
                    REFERENCES "{schema_name}".eairi_auth_users(user_id)
                    ON DELETE RESTRICT,
                role VARCHAR(16) NOT NULL
                    CONSTRAINT custom_legacy_role_allowlist
                    CHECK (role IN ('OWNER', 'ADMIN', 'SUBMITTER', 'VIEWER')),
                status VARCHAR(12) NOT NULL
                    CHECK (status IN ('ACTIVE', 'DISABLED')),
                created_at TIMESTAMPTZ NOT NULL,
                PRIMARY KEY (client_id, user_id)
            )
        """))
        connection.execute(text(f"""
            CREATE TABLE "{schema_name}".eairi_client_credentials (
                credential_id VARCHAR(36) PRIMARY KEY,
                client_id VARCHAR(36) NOT NULL
                    REFERENCES "{schema_name}".eairi_clients(client_id)
                    ON DELETE RESTRICT,
                auth_method VARCHAR(16) NOT NULL
                    CHECK (auth_method IN ('CLIENT_SECRET', 'MTLS', 'SFTP_SSH')),
                credential_ref TEXT NOT NULL,
                secret_verifier BYTEA,
                status VARCHAR(12) NOT NULL
                    CHECK (status IN ('ACTIVE', 'DISABLED', 'REVOKED')),
                expires_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL,
                UNIQUE (client_id, credential_ref),
                UNIQUE (credential_id, client_id)
            )
        """))
        connection.execute(text(f"""
            CREATE TABLE "{schema_name}".eairi_auth_sessions (
                session_id VARCHAR(36) PRIMARY KEY,
                client_id VARCHAR(36) NOT NULL
                    REFERENCES "{schema_name}".eairi_clients(client_id)
                    ON DELETE RESTRICT,
                user_id VARCHAR(36),
                credential_id VARCHAR(36),
                auth_method VARCHAR(16) NOT NULL,
                session_token_hash BYTEA UNIQUE,
                issued_at TIMESTAMPTZ NOT NULL,
                expires_at TIMESTAMPTZ NOT NULL,
                revoked_at TIMESTAMPTZ,
                CONSTRAINT custom_legacy_session_time_check
                    CHECK (expires_at > issued_at),
                CHECK ((user_id IS NOT NULL AND credential_id IS NULL)
                    OR (user_id IS NULL AND credential_id IS NOT NULL)),
                FOREIGN KEY (client_id, user_id)
                    REFERENCES "{schema_name}".eairi_client_memberships(client_id, user_id)
                    ON DELETE RESTRICT,
                FOREIGN KEY (credential_id, client_id)
                    REFERENCES "{schema_name}".eairi_client_credentials(credential_id, client_id)
                    ON DELETE RESTRICT,
                UNIQUE (session_id, client_id)
            )
        """))
        connection.execute(text(f"""
            INSERT INTO "{schema_name}".eairi_clients
                (client_id, display_name, status, created_at)
            VALUES ('existing-client', 'Existing Client', 'ACTIVE', CURRENT_TIMESTAMP)
        """))
        connection.execute(text(f"""
            INSERT INTO "{schema_name}".eairi_auth_users
                (user_id, issuer, subject, status, created_at)
            VALUES ('existing-user', 'local', 'existing@example.test',
                    'ACTIVE', CURRENT_TIMESTAMP)
        """))
        connection.execute(text(f"""
            INSERT INTO "{schema_name}".eairi_client_memberships
                (client_id, user_id, role, status, created_at)
            VALUES ('existing-client', 'existing-user', 'OWNER', 'ACTIVE',
                    CURRENT_TIMESTAMP)
        """))
        connection.execute(text(f"""
            INSERT INTO "{schema_name}".eairi_client_credentials
                (credential_id, client_id, auth_method, credential_ref,
                 secret_verifier, status, created_at)
            VALUES ('existing-credential', 'existing-client', 'CLIENT_SECRET',
                    'legacy-ref', NULL, 'ACTIVE', CURRENT_TIMESTAMP)
        """))
        connection.execute(text(f"""
            INSERT INTO "{schema_name}".eairi_auth_sessions
                (session_id, client_id, credential_id, auth_method,
                 session_token_hash, issued_at, expires_at)
            VALUES ('legacy-session', 'existing-client', 'existing-credential',
                    'CLIENT_SECRET', decode(repeat('ab', 32), 'hex'),
                    CURRENT_TIMESTAMP, CURRENT_TIMESTAMP + INTERVAL '1 hour')
        """))
        connection.execute(text(f"""
            INSERT INTO "{schema_name}".eairi_messages
                (id, client_id, raw_payload, status, received_ts)
            VALUES (927001, 'existing-client', '{{"uti":"legacy"}}',
                    'INVALID', CURRENT_TIMESTAMP)
        """))
        connection.execute(text(f"""
            INSERT INTO "{schema_name}".eairi_message_errors
                (id, message_id, exception_id, error_code, severity,
                 error_description, created_ts)
            VALUES (927002, 927001, 'legacy-exception', 'INVALID_UTI',
                    'ERROR', 'Preserve this legacy exception',
                    CURRENT_TIMESTAMP)
        """))
        connection.execute(text(f"""
            INSERT INTO "{schema_name}".eairi_investigations
                (investigation_id, message_error_id, status, prompt_version,
                 likely_root_cause, analysis, confidence, created_at)
            VALUES ('legacy-investigation', 927002, 'COMPLETED', 'prompt-v1',
                    'Legacy root cause', 'Legacy analysis', 0.9,
                    CURRENT_TIMESTAMP)
        """))
        connection.execute(text(f"""
            INSERT INTO "{schema_name}".eairi_investigation_items
                (investigation_id, item_type, position, title, content)
            VALUES ('legacy-investigation', 'EVIDENCE', 1,
                    'Legacy evidence', 'Retain this evidence')
        """))
        _create_independent_legacy_submission_fixture(connection, schema_name)
        connection.execute(text(f"""
            INSERT INTO "{schema_name}".eairi_submissions
                (submission_id, client_id, session_id, channel, idempotency_key,
                 request_fingerprint, status, queued_at, finished_at)
            VALUES ('legacy-submission', 'existing-client', 'legacy-session',
                    'PORTAL', 'legacy-idempotency-key', repeat('f', 64),
                    'COMPLETED', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        """))
        connection.execute(text(f"""
            INSERT INTO "{schema_name}".eairi_submission_files
                (submission_file_id, client_id, submission_id, original_filename,
                 object_key, object_version, expected_sha256, verified_sha256,
                 expected_size_bytes, stored_size_bytes, detected_format, status)
            VALUES ('legacy-file', 'existing-client', 'legacy-submission',
                    'legacy.csv', 'legacy/object/key', 'version-1', repeat('a', 64),
                    repeat('a', 64), 12, 12, 'CSV', 'STORED')
        """))
        connection.execute(text(f"""
            INSERT INTO "{schema_name}".eairi_submission_jobs
                (job_id, client_id, submission_id, status, attempt_count,
                 max_attempts, available_at, fencing_token, checkpoint_file_id)
            VALUES ('legacy-job', 'existing-client', 'legacy-submission', 'QUEUED',
                    0, 3, CURRENT_TIMESTAMP, 1, 'legacy-file')
        """))
        connection.execute(text(f"""
            INSERT INTO "{schema_name}".eairi_submission_records
                (submission_record_id, client_id, submission_id, submission_file_id,
                 source_record_number, source_locator, raw_record_sha256,
                 canonical_payload, status)
            VALUES ('legacy-record', 'existing-client', 'legacy-submission',
                    'legacy-file', 1, 'row:1', repeat('b', 64),
                '{{"record":"legacy"}}'::jsonb, 'PARSED')
        """))
        connection.execute(text(f"""
            INSERT INTO "{schema_name}".eairi_submission_events
                (client_id, submission_id, submission_file_id, job_id,
                 actor_session_id, actor_type, event_type, details)
            VALUES ('existing-client', 'legacy-submission', 'legacy-file',
                    'legacy-job', 'legacy-session', 'CLIENT', 'SUBMISSION_CREATED',
                    '{{"source":"legacy"}}'::jsonb)
        """))

    legacy_engine = create_engine(schema_url)
    try:
        with admin_engine.begin() as connection:
            quoted_legacy_schema = (
                admin_engine.dialect.identifier_preparer.quote(legacy_schema)
            )
            connection.execute(
                text(f"CREATE SCHEMA {quoted_legacy_schema}")
            )
            connection.execute(text(f"""
                CREATE TABLE {quoted_legacy_schema}.eairi_submission_files (
                    submission_file_id VARCHAR(36) PRIMARY KEY
                )
            """))

        with pytest.raises(
            RuntimeError,
            match="contains an incomplete or unexpected table family",
        ):
            prepare_legacy_submission_schema(
                legacy_engine,
                source_schema=schema_name,
                legacy_schema=legacy_schema,
                apply=True,
            )

        with admin_engine.connect() as connection:
            assert connection.execute(text("""
                SELECT to_regclass(:table_name) IS NOT NULL
            """), {
                "table_name": f"{schema_name}.eairi_submissions"
            }).scalar_one()
            assert connection.execute(text("""
                SELECT to_regclass(:table_name) IS NOT NULL
            """), {
                "table_name": f"{legacy_schema}.eairi_submission_files"
            }).scalar_one()
        with admin_engine.begin() as connection:
            connection.execute(
                DropSchema(legacy_schema, cascade=True, if_exists=True)
            )

        canonical_mismatches = (
            (
                "columns",
                f'ALTER TABLE "{schema_name}".eairi_submission_files '
                "ALTER COLUMN original_filename TYPE VARCHAR(255)",
                f'ALTER TABLE "{schema_name}".eairi_submission_files '
                "ALTER COLUMN original_filename TYPE TEXT",
            ),
            (
                "columns",
                f'ALTER TABLE "{schema_name}".eairi_submission_files '
                "ALTER COLUMN status DROP NOT NULL",
                f'ALTER TABLE "{schema_name}".eairi_submission_files '
                "ALTER COLUMN status SET NOT NULL",
            ),
            (
                "columns",
                f'ALTER TABLE "{schema_name}".eairi_submission_jobs '
                "ALTER COLUMN attempt_count DROP DEFAULT",
                f'ALTER TABLE "{schema_name}".eairi_submission_jobs '
                "ALTER COLUMN attempt_count SET DEFAULT 0",
            ),
            (
                "primary key",
                f'ALTER TABLE "{schema_name}".eairi_submission_events '
                "DROP CONSTRAINT eairi_submission_events_pkey",
                f'ALTER TABLE "{schema_name}".eairi_submission_events '
                "ADD CONSTRAINT eairi_submission_events_pkey PRIMARY KEY (event_id)",
            ),
            (
                "unique constraints",
                f'ALTER TABLE "{schema_name}".eairi_submissions '
                "DROP CONSTRAINT eairi_submissions_client_id_idempotency_key_key",
                f'ALTER TABLE "{schema_name}".eairi_submissions '
                "ADD CONSTRAINT eairi_submissions_client_id_idempotency_key_key "
                "UNIQUE (client_id, idempotency_key)",
            ),
            (
                "check constraints",
                f'ALTER TABLE "{schema_name}".eairi_submissions '
                "DROP CONSTRAINT eairi_submissions_channel_check",
                f'ALTER TABLE "{schema_name}".eairi_submissions '
                "ADD CONSTRAINT eairi_submissions_channel_check "
                "CHECK (channel IN ('PORTAL', 'API', 'SFTP'))",
            ),
            (
                "indexes",
                f'DROP INDEX "{schema_name}".ix_eairi_submission_client_created',
                f'CREATE INDEX ix_eairi_submission_client_created '
                f'ON "{schema_name}".eairi_submissions '
                "(client_id, created_at DESC)",
            ),
            (
                "foreign keys",
                f'ALTER TABLE "{schema_name}".eairi_submission_records '
                "DROP CONSTRAINT eairi_submission_records_message_id_fkey",
                f'ALTER TABLE "{schema_name}".eairi_submission_records '
                "ADD CONSTRAINT eairi_submission_records_message_id_fkey "
                f'FOREIGN KEY (message_id) REFERENCES "{schema_name}".eairi_messages(id) '
                "ON DELETE RESTRICT",
            ),
        )
        diagnostic_verified = False
        for category, mutation, restoration in canonical_mismatches:
            with admin_engine.begin() as connection:
                connection.execute(text(mutation))
            if category == "columns" and not diagnostic_verified:
                prepare_legacy_submission_schema(
                    legacy_engine,
                    source_schema=schema_name,
                    legacy_schema=legacy_schema,
                    diagnose=True,
                )
                diagnostic_output = capsys.readouterr().out
                assert "original_filename.normalized_type" in diagnostic_output
                assert "canonical='TEXT'" in diagnostic_output
                assert "live='VARCHAR(255)'" in diagnostic_output
                jobs_diagnostic = diagnostic_output.split(
                    "TABLE "
                    f"{schema_name}.eairi_submission_jobs\n",
                    maxsplit=1,
                )[1].split(
                    "TABLE "
                    f"{schema_name}.eairi_submission_records\n",
                    maxsplit=1,
                )[0]
                fencing_token_signature = (
                    "'column_name': 'fencing_token', "
                    "'normalized_type': 'BIGINT', 'nullable': False, "
                    "'normalized_default': '0', 'identity': None, "
                    "'computed': None"
                )
                assert jobs_diagnostic.count(fencing_token_signature) == 2
                assert "column field differences:\n    none" in jobs_diagnostic
                with admin_engine.connect() as connection:
                    assert connection.execute(text("""
                        SELECT count(*)
                        FROM information_schema.schemata
                        WHERE schema_name LIKE 'eairi_legacy_expected_%'
                    """)).scalar_one() == 0
                diagnostic_verified = True
            with pytest.raises(
                RuntimeError,
                match=f"does not match the canonical submission schema.*{category}",
            ):
                prepare_legacy_submission_schema(
                    legacy_engine,
                    source_schema=schema_name,
                    legacy_schema=legacy_schema,
                    apply=True,
                )
            with admin_engine.begin() as connection:
                connection.execute(text(restoration))
                assert connection.execute(text("""
                    SELECT to_regclass(:table_name) IS NOT NULL
                """), {
                    "table_name": f"{schema_name}.eairi_submissions"
                }).scalar_one()

        with admin_engine.connect() as connection:
            assert connection.execute(text("""
                SELECT to_regclass(:table_name) IS NULL
            """), {
                "table_name": f"{legacy_schema}.eairi_submissions"
            }).scalar_one()
            assert connection.execute(text("""
                SELECT count(*)
                FROM information_schema.schemata
                WHERE schema_name LIKE 'eairi_legacy_expected_%'
            """)).scalar_one() == 0

        dry_run_counts = prepare_legacy_submission_schema(
            legacy_engine,
            source_schema=schema_name,
            legacy_schema=legacy_schema,
        )
        assert set(dry_run_counts) == {
            "eairi_submissions",
            "eairi_submission_files",
            "eairi_submission_jobs",
            "eairi_submission_records",
            "eairi_submission_events",
        }
        with legacy_engine.connect() as connection:
            assert connection.execute(
                text("""
                    SELECT to_regclass(:table_name) IS NOT NULL
                """),
                    {"table_name": f"{schema_name}.eairi_submissions"},
            ).scalar_one()
            assert connection.execute(text("""
                SELECT to_regclass(:table_name) IS NULL
            """), {
                "table_name": f"{legacy_schema}.eairi_submissions"
            }).scalar_one()

        counts = prepare_legacy_submission_schema(
            legacy_engine,
            source_schema=schema_name,
            legacy_schema=legacy_schema,
            apply=True,
        )
        assert set(counts) == LEGACY_SUBMISSION_TABLES
        assert set(counts.values()) == {1}
        assert prepare_legacy_submission_schema(
            legacy_engine,
            source_schema=schema_name,
            legacy_schema=legacy_schema,
            apply=True,
        ) == counts
        inspector = inspect(legacy_engine)
        assert {
            "ix_eairi_submission_client_created",
            "uq_eairi_submission_client_ref",
        } <= {
            index["name"]
            for index in inspector.get_indexes(
                "eairi_submissions", schema=legacy_schema
            )
        }
        assert {
            "ix_eairi_submission_job_claimable",
            "ix_eairi_submission_job_expired_lease",
        } <= {
            index["name"]
            for index in inspector.get_indexes(
                "eairi_submission_jobs", schema=legacy_schema
            )
        }
        assert {
            "eairi_submission_jobs_check1",
            "eairi_submission_jobs_status_check",
        } <= {
            constraint["name"]
            for constraint in inspector.get_check_constraints(
                "eairi_submission_jobs", schema=legacy_schema
            )
        }
        record_message_fk = next(
            foreign_key
            for foreign_key in inspector.get_foreign_keys(
                "eairi_submission_records", schema=legacy_schema
            )
            if foreign_key["name"] == "eairi_submission_records_message_id_fkey"
        )
        assert record_message_fk["referred_table"] == "eairi_messages"
        event_session_fk = next(
            foreign_key
            for foreign_key in inspector.get_foreign_keys(
                "eairi_submission_events", schema=legacy_schema
            )
            if foreign_key["name"]
            == "eairi_submission_events_actor_session_id_client_id_fkey"
        )
        assert (
            event_session_fk["referred_table"] == "eairi_auth_sessions"
        )
        with legacy_engine.connect() as connection:
            assert _foreign_key_target_schema(
                connection,
                legacy_schema,
                "eairi_submission_records",
                "eairi_submission_records_message_id_fkey",
            ) == schema_name
            assert _foreign_key_target_schema(
                connection,
                legacy_schema,
                "eairi_submission_events",
                "eairi_submission_events_actor_session_id_client_id_fkey",
            ) == schema_name

        with legacy_engine.connect() as connection:
            assert connection.execute(text("""
                SELECT count(*)
                FROM information_schema.schemata
                WHERE schema_name LIKE 'eairi_legacy_expected_%'
            """)).scalar_one() == 0
        with legacy_engine.connect() as connection:
            assert connection.execute(text("""
                SELECT to_regclass(:table_name) IS NULL
            """), {
                "table_name": f"{schema_name}.eairi_submission_events"
            }).scalar_one()
            sequence_name = connection.execute(text("""
                SELECT pg_get_serial_sequence(
                    :table_name, 'event_id'
                )
            """), {
                "table_name": f"{legacy_schema}.eairi_submission_events"
            }).scalar_one()
            assert sequence_name == (
                f"{legacy_schema}.eairi_submission_events_event_id_seq"
            )
            assert connection.execute(
                text("SELECT nextval(CAST(:sequence_name AS regclass))"),
                {"sequence_name": sequence_name},
            ).scalar_one() == 2
    finally:
        legacy_engine.dispose()

    command.upgrade(alembic_config, "head")

    engine = create_engine(schema_url)
    try:
        legacy_schema_sql = engine.dialect.identifier_preparer.quote(
            legacy_schema
        )
        with engine.begin() as connection:
            assert connection.execute(
                text(
                    "SELECT display_name FROM eairi_clients "
                    "WHERE client_id = 'existing-client'"
                )
            ).scalar_one() == "Existing Client"
            assert connection.execute(
                text(
                    "SELECT role FROM eairi_client_memberships "
                    "WHERE user_id = 'existing-user'"
                )
            ).scalar_one() == "OWNER"
            assert connection.execute(
                text(
                    "SELECT auth_method FROM eairi_client_credentials "
                    "WHERE credential_id = 'existing-credential'"
                )
            ).scalar_one() == "CLIENT_SECRET"
            assert connection.execute(text("""
                SELECT analysis
                FROM eairi_investigations
                WHERE investigation_id = 'legacy-investigation'
            """)).scalar_one() == "Legacy analysis"
            assert connection.execute(text("""
                SELECT content
                FROM eairi_investigation_items
                WHERE investigation_id = 'legacy-investigation'
            """)).scalar_one() == "Retain this evidence"
            for role in ("ADMIN", "CLIENT_ADMIN", "CLIENT_USER"):
                connection.execute(
                    text(
                        "UPDATE eairi_client_memberships SET role = :role "
                        "WHERE user_id = 'existing-user'"
                    ),
                    {"role": role},
                )
                assert connection.execute(
                    text(
                        "SELECT role FROM eairi_client_memberships "
                        "WHERE user_id = 'existing-user'"
                    )
                ).scalar_one() == role
            connection.execute(
                text(
                    "UPDATE eairi_client_memberships SET role = 'OWNER' "
                    "WHERE user_id = 'existing-user'"
                )
            )
            timestamp_type = connection.execute(text("""
                SELECT data_type
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = 'eairi_auth_sessions'
                  AND column_name = 'expires_at'
            """)).scalar_one()
            assert timestamp_type == "timestamp with time zone"
            preserved_tables = set(
                inspect(engine).get_table_names(schema=legacy_schema)
            )
            application_tables = set(
                inspect(engine).get_table_names(schema=schema_name)
            )
            assert LEGACY_SUBMISSION_TABLES <= preserved_tables
            assert not LEGACY_SUBMISSION_TABLES & application_tables
            assert {
                "eairi_transaction_submissions",
                "eairi_transaction_submission_items",
            } <= application_tables
            for legacy_table in LEGACY_SUBMISSION_TABLES:
                assert connection.execute(
                    text(
                        f'SELECT count(*) FROM {legacy_schema_sql}."{legacy_table}"'
                    )
                ).scalar_one() == 1
            assert connection.execute(text(f"""
                SELECT count(*)
                FROM {legacy_schema_sql}.eairi_submission_events e
                JOIN {legacy_schema_sql}.eairi_submissions s
                    USING (client_id, submission_id)
                JOIN {legacy_schema_sql}.eairi_submission_files f
                    USING (client_id, submission_id)
                JOIN {legacy_schema_sql}.eairi_submission_jobs j
                    USING (client_id, submission_id)
                JOIN {legacy_schema_sql}.eairi_submission_records r
                    USING (client_id, submission_id)
                WHERE s.submission_id = 'legacy-submission'
                  AND f.submission_file_id = 'legacy-file'
                  AND j.job_id = 'legacy-job'
                  AND r.submission_record_id = 'legacy-record'
                  AND e.event_id = 1
            """)).scalar_one() == 1

        command.downgrade(alembic_config, "47c1d9a28e63")
        with engine.connect() as connection:
            assert connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one() == "47c1d9a28e63"
            assert connection.execute(text("""
                SELECT analysis
                FROM eairi_investigations
                WHERE investigation_id = 'legacy-investigation'
            """)).scalar_one() == "Legacy analysis"
            assert connection.execute(text(f"""
                SELECT count(*)
                FROM {legacy_schema_sql}.eairi_submissions
                WHERE submission_id = 'legacy-submission'
            """)).scalar_one() == 1
    finally:
        engine.dispose()

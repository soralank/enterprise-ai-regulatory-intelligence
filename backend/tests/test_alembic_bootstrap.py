import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from backend.app.core.config import settings

ROOT = Path(__file__).resolve().parents[2]
HEAD_REVISION = "31a7c4e8d2f1"
PRE_VALIDATION_REVISION = "d3c42f9a17b6"
LEGACY_CORE_TABLES = {
    "eairi_messages",
    "eairi_message_errors",
    "eairi_transaction_log",
    "eairi_investigations",
    "eairi_investigation_items",
}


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
        alembic_config.cmd_opts = SimpleNamespace(
            cmd=(command.upgrade, ["revision"], ["sql", "tag"])
        )
        yield admin_engine, schema_url, schema_name, alembic_config
    finally:
        with admin_engine.begin() as connection:
            connection.execute(DropSchema(schema_name, cascade=True))
        admin_engine.dispose()


def test_clean_schema_upgrades_to_head(empty_postgres_schema):
    _admin_engine, schema_url, schema_name, alembic_config = empty_postgres_schema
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
        } <= table_names
        assert {
            "eairi_clients",
            "eairi_auth_users",
            "eairi_client_memberships",
            "eairi_client_credentials",
            "eairi_auth_sessions",
        } <= table_names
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
    finally:
        engine.dispose()


def test_upgrade_refuses_unversioned_partial_schema(
    empty_postgres_schema,
):
    admin_engine, _schema_url, schema_name, alembic_config = empty_postgres_schema
    with admin_engine.begin() as connection:
        connection.execute(
            text(
                f'CREATE TABLE "{schema_name}".eairi_messages '
                "(id integer PRIMARY KEY)"
            )
        )

    with pytest.raises(RuntimeError, match="unversioned, non-empty"):
        command.upgrade(alembic_config, "head")


def test_existing_auth_schema_upgrades_without_losing_client_records(
    empty_postgres_schema,
):
    admin_engine, schema_url, schema_name, alembic_config = empty_postgres_schema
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
                client_id VARCHAR(36) NOT NULL,
                user_id VARCHAR(36) NOT NULL,
                role VARCHAR(16) NOT NULL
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
                client_id VARCHAR(36) NOT NULL,
                auth_method VARCHAR(16) NOT NULL
                    CHECK (auth_method IN ('CLIENT_SECRET', 'MTLS', 'SFTP_SSH')),
                credential_ref TEXT NOT NULL,
                secret_verifier BYTEA,
                status VARCHAR(12) NOT NULL
                    CHECK (status IN ('ACTIVE', 'DISABLED', 'REVOKED')),
                expires_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL,
                UNIQUE (client_id, credential_ref)
            )
        """))
        connection.execute(text(f"""
            CREATE TABLE "{schema_name}".eairi_auth_sessions (
                session_id VARCHAR(36) PRIMARY KEY,
                client_id VARCHAR(36) NOT NULL,
                user_id VARCHAR(36),
                credential_id VARCHAR(36),
                auth_method VARCHAR(16) NOT NULL,
                session_token_hash BYTEA UNIQUE,
                issued_at TIMESTAMPTZ NOT NULL,
                expires_at TIMESTAMPTZ NOT NULL,
                revoked_at TIMESTAMPTZ,
                CHECK (expires_at > issued_at),
                CHECK ((user_id IS NOT NULL AND credential_id IS NULL)
                    OR (user_id IS NULL AND credential_id IS NOT NULL))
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

    command.upgrade(alembic_config, "head")

    engine = create_engine(schema_url)
    try:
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
            connection.execute(text("""
                INSERT INTO eairi_client_memberships
                    (client_id, user_id, role, status, created_at)
                VALUES ('existing-client', 'new-user', 'CLIENT_USER', 'ACTIVE',
                        CURRENT_TIMESTAMP)
            """))
            connection.execute(text("""
                INSERT INTO eairi_client_credentials
                    (credential_id, client_id, auth_method, credential_ref,
                     secret_verifier, status, created_at)
                VALUES ('new-credential', 'existing-client', 'PASSWORD',
                        'new-user', NULL, 'ACTIVE', CURRENT_TIMESTAMP)
            """))
    finally:
        engine.dispose()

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
HEAD_REVISION = "8fc14a74b203"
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

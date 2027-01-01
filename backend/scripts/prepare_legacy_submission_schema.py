"""Prepare the published submission migrations for an existing legacy schema.

Run with --apply only for a database still at Alembic revision 8fc14a74b203.
The operation moves existing relations into eairi_legacy in one transaction;
it does not copy or delete rows, and PostgreSQL keeps their constraints and
foreign-key targets.
"""

from __future__ import annotations

import argparse
import importlib.util
import re
from pathlib import Path
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

from backend.app.core.config import settings

EXPECTED_REVISION = "8fc14a74b203"
SCHEMA_MIGRATION_REVISION = "58b6a2d9f410"
LEGACY_SCHEMA = "eairi_legacy"
LEGACY_TABLES = (
    "eairi_submissions",
    "eairi_submission_files",
    "eairi_submission_jobs",
    "eairi_submission_records",
    "eairi_submission_events",
)
TEST_LEGACY_SCHEMA_PATTERN = re.compile(r"eairi_legacy_test_[0-9a-f]{32}\Z")
COLUMN_SIGNATURE_FIELDS = (
    "column_name",
    "normalized_type",
    "nullable",
    "normalized_default",
    "identity",
    "computed",
)


def prepare_legacy_submission_schema(
    engine: Engine,
    *,
    source_schema: str | None = None,
    legacy_schema: str = LEGACY_SCHEMA,
    apply: bool = False,
    diagnose: bool = False,
) -> dict[str, int]:
    """Validate the legacy family, then optionally move it transactionally."""
    if apply and diagnose:
        raise ValueError("Diagnostic mode cannot be combined with --apply.")
    if legacy_schema != LEGACY_SCHEMA and not TEST_LEGACY_SCHEMA_PATTERN.fullmatch(
        legacy_schema
    ):
        raise ValueError(
            "Non-production legacy schemas must use a generated "
            "eairi_legacy_test_<uuid> name."
        )
    preparer = engine.dialect.identifier_preparer
    with engine.begin() as connection:
        if source_schema is None:
            source_schema = connection.execute(
                text("SELECT current_schema()")
            ).scalar_one_or_none()
        if source_schema is None:
            raise RuntimeError("The database connection has no current schema.")
        if source_schema == legacy_schema:
            raise RuntimeError(
                f"The source schema cannot already be {legacy_schema!r}."
            )
        quoted_schema = preparer.quote(source_schema)
        quoted_legacy_schema = preparer.quote(legacy_schema)
        revision_table = connection.execute(
            text(
                "SELECT to_regclass(:name) IS NOT NULL"
            ),
            {"name": f"{source_schema}.alembic_version"},
        ).scalar_one()
        if not revision_table:
            raise RuntimeError("The source schema has no Alembic revision table.")
        revision = connection.execute(
            text(f"SELECT version_num FROM {quoted_schema}.alembic_version")
        ).scalars().all()
        if revision != [EXPECTED_REVISION]:
            raise RuntimeError(
                "Legacy submission preparation requires exactly Alembic "
                f"revision {EXPECTED_REVISION}; found {revision!r}."
            )

        present = {
            row[0]
            for row in connection.execute(
                text("""
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = :schema AND table_type = 'BASE TABLE'
                """),
                {"schema": source_schema},
            )
        }
        legacy_schema_exists = connection.execute(
            text("""
                SELECT EXISTS (
                    SELECT 1 FROM information_schema.schemata
                    WHERE schema_name = :schema
                )
            """),
            {"schema": legacy_schema},
        ).scalar_one()
        target_tables = set()
        if legacy_schema_exists:
            target_tables = {
                row[0]
                for row in connection.execute(
                    text("""
                        SELECT table_name
                        FROM information_schema.tables
                        WHERE table_schema = :schema
                          AND table_type = 'BASE TABLE'
                    """),
                    {"schema": legacy_schema},
                )
            }
        target_present = set(LEGACY_TABLES) & target_tables

        old_renamed_names = {f"eairi_legacy_{name.removeprefix('eairi_')}"
                             for name in LEGACY_TABLES}
        if old_renamed_names & present or old_renamed_names & target_tables:
            raise RuntimeError(
                "Found the obsolete same-schema eairi_legacy_* layout; "
                "manual reconciliation is required before migration."
            )
        if target_tables and target_tables != set(LEGACY_TABLES):
            raise RuntimeError(
                f"The {legacy_schema} schema contains an incomplete or "
                "unexpected table family."
            )

        source_present = set(LEGACY_TABLES) & present
        if target_present:
            if target_present != set(LEGACY_TABLES) or source_present:
                raise RuntimeError(
                    f"The {legacy_schema} schema contains a partial family or the "
                    "source schema still contains legacy tables."
                )
            if diagnose:
                _diagnose_legacy_family(connection, legacy_schema, source_schema)
            else:
                _validate_legacy_family(
                    connection, legacy_schema, source_schema
                )
            return _row_counts(connection, quoted_legacy_schema, LEGACY_TABLES)

        if source_present != set(LEGACY_TABLES):
            raise RuntimeError(
                "Expected all five legacy submission tables in the source schema "
                f"or all five in {legacy_schema}; found a partial or conflicting "
                "family."
            )

        if diagnose:
            _diagnose_legacy_family(connection, source_schema, source_schema)
        else:
            _validate_legacy_family(connection, source_schema, source_schema)
        counts = _row_counts(connection, quoted_schema, LEGACY_TABLES)
        if not apply:
            return counts

        connection.execute(
            text(f"CREATE SCHEMA IF NOT EXISTS {quoted_legacy_schema}")
        )
        for table_name in LEGACY_TABLES:
            connection.execute(
                text(
                    f"ALTER TABLE {quoted_schema}.{preparer.quote(table_name)} "
                    f"SET SCHEMA {quoted_legacy_schema}"
                )
            )
        return _row_counts(connection, quoted_legacy_schema, LEGACY_TABLES)


def _validate_legacy_family(
    connection, family_schema: str, application_schema: str
) -> None:
    migration = _load_schema_migration()
    savepoint = connection.begin_nested()
    try:
        migration._validate_legacy_submission_family(
            connection, family_schema, application_schema
        )
    finally:
        savepoint.rollback()


def _diagnose_legacy_family(
    connection, family_schema: str, application_schema: str
) -> None:
    migration = _load_schema_migration()
    canonical_schema = f"eairi_legacy_expected_{uuid4().hex}"
    preparer = connection.dialect.identifier_preparer
    quoted_schema = preparer.quote(canonical_schema)
    savepoint = connection.begin_nested()
    try:
        target = connection.execute(text("""
            SELECT current_database(), current_schema(), current_user
        """)).one()
        print(
            "Diagnostic connection: "
            f"database={target[0]!r}, schema={target[1]!r}, role={target[2]!r}"
        )
        connection.execute(text(f"CREATE SCHEMA {quoted_schema}"))
        operations = Operations(MigrationContext.configure(connection))
        migration._create_legacy_submission_family(
            application_schema,
            legacy_schema=canonical_schema,
            operations=operations,
        )
        canonical = migration._legacy_family_signature(
            connection, canonical_schema, application_schema
        )
        live = migration._legacy_family_signature(
            connection, family_schema, application_schema
        )
        _print_column_diagnostics(family_schema, canonical, live)
        _print_schema_difference_summary(canonical, live)
    finally:
        savepoint.rollback()
    schema_remains = connection.execute(
        text("""
            SELECT EXISTS (
                SELECT 1 FROM information_schema.schemata
                WHERE schema_name = :schema
            )
        """),
        {"schema": canonical_schema},
    ).scalar_one()
    if schema_remains:
        raise RuntimeError(
            "The temporary canonical diagnostic schema remained after rollback."
        )


def _print_column_diagnostics(
    family_schema: str, canonical: dict, live: dict
) -> None:
    for table_name in LEGACY_TABLES:
        print(f"TABLE {family_schema}.{table_name}")
        print("  canonical column signature:")
        for signature in canonical[table_name]["columns"]:
            print(f"    {dict(zip(COLUMN_SIGNATURE_FIELDS, signature))!r}")
        print("  live column signature:")
        for signature in live[table_name]["columns"]:
            print(f"    {dict(zip(COLUMN_SIGNATURE_FIELDS, signature))!r}")

        canonical_columns = {
            signature[0]: dict(zip(COLUMN_SIGNATURE_FIELDS, signature))
            for signature in canonical[table_name]["columns"]
        }
        live_columns = {
            signature[0]: dict(zip(COLUMN_SIGNATURE_FIELDS, signature))
            for signature in live[table_name]["columns"]
        }
        differences = []
        for column_name in sorted(canonical_columns.keys() | live_columns.keys()):
            canonical_column = canonical_columns.get(column_name)
            live_column = live_columns.get(column_name)
            if canonical_column is None or live_column is None:
                differences.append(
                    f"    {column_name}: "
                    f"canonical={'present' if canonical_column else 'missing'}, "
                    f"live={'present' if live_column else 'missing'}"
                )
                continue
            for field in COLUMN_SIGNATURE_FIELDS[1:]:
                if canonical_column[field] != live_column[field]:
                    differences.append(
                        f"    {column_name}.{field}: "
                        f"canonical={canonical_column[field]!r}, "
                        f"live={live_column[field]!r}"
                    )
        print("  column field differences:")
        if differences:
            print("\n".join(differences))
        else:
            print("    none")


def _print_schema_difference_summary(canonical: dict, live: dict) -> None:
    any_difference = False
    print("Full signature category differences:")
    for table_name in LEGACY_TABLES:
        differences = [
            category
            for category in canonical[table_name]
            if canonical[table_name][category] != live[table_name][category]
        ]
        if differences:
            any_difference = True
        print(f"  {table_name}: {differences or 'none'}")
    if not any_difference:
        print(
            "Result: all five live signatures match canonical; the reported "
            "mismatch did not reproduce on this connection."
        )


def _load_schema_migration():
    migration_path = (
        Path(__file__).resolve().parents[2]
        / "migrations"
        / "versions"
        / f"{SCHEMA_MIGRATION_REVISION}_finalize_submission_schema.py"
    )
    spec = importlib.util.spec_from_file_location(
        "_eairi_submission_schema_revision_58", migration_path
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(
            f"Unable to load canonical schema migration {migration_path}."
        )
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def _row_counts(
    connection,
    quoted_schema: str,
    table_names: tuple[str, ...],
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table_name in table_names:
        counts[table_name] = int(
            connection.execute(
                text(f"SELECT count(*) FROM {quoted_schema}.{table_name}")
            ).scalar_one()
        )
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Validate or move the legacy submission table family before "
            "running the published Alembic revisions."
        )
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--apply",
        action="store_true",
        help="move tables transactionally; default is a read-only check",
    )
    mode.add_argument(
        "--diagnose",
        action="store_true",
        help=(
            "print canonical/live SQLAlchemy column signatures and differences; "
            "temporary validation DDL is rolled back"
        ),
    )
    arguments = parser.parse_args()
    url = make_url(settings.database_url)
    if url.get_backend_name() != "postgresql":
        raise SystemExit("Legacy submission preparation requires PostgreSQL.")
    engine = create_engine(url, pool_pre_ping=True)
    try:
        counts = prepare_legacy_submission_schema(
            engine, apply=arguments.apply, diagnose=arguments.diagnose
        )
    finally:
        engine.dispose()
    if arguments.apply:
        action = "moved"
    elif arguments.diagnose:
        action = "diagnosed (no persistent changes)"
    else:
        action = "validated (dry run)"
    print(f"Legacy submission schema {action}; row counts: {counts}")


if __name__ == "__main__":
    main()

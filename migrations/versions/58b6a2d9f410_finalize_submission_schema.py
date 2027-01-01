"""finalize the additive transaction submission schema

Revision ID: 58b6a2d9f410
Revises: 47c1d9a28e63
"""
from typing import Sequence, Union
import re
from uuid import uuid4

from alembic import op
from alembic.migration import MigrationContext
from alembic.operations import Operations
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "58b6a2d9f410"
down_revision: Union[str, Sequence[str], None] = "47c1d9a28e63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LEGACY_SCHEMA = "eairi_legacy"
LEGACY_TABLES = (
    "eairi_submissions",
    "eairi_submission_files",
    "eairi_submission_jobs",
    "eairi_submission_records",
    "eairi_submission_events",
)
TEST_LEGACY_SCHEMA_ATTRIBUTE = "eairi_test_legacy_schema"
TEST_LEGACY_SCHEMA_PATTERN = re.compile(r"eairi_legacy_test_[0-9a-f]{32}\Z")


def upgrade() -> None:
    bind = op.get_bind()
    legacy_schema = _legacy_schema_for_migration()
    application_schema = bind.execute(
        sa.text("SELECT current_schema()")
    ).scalar_one()
    _upgrade_auth_contract(bind)
    _rename_published_submission_tables()
    _reject_unmoved_legacy_tables(bind, application_schema, legacy_schema)
    present = _legacy_tables_present(bind, legacy_schema)
    if present == set():
        _create_legacy_submission_family(
            application_schema, legacy_schema=legacy_schema
        )
    elif present != set(LEGACY_TABLES):
        raise RuntimeError(
            f"Expected either none or all five legacy tables in {legacy_schema}."
        )
    _validate_legacy_submission_family(bind, legacy_schema, application_schema)


def _legacy_schema_for_migration() -> str:
    configured_schema = op.get_context().config.attributes.get(
        TEST_LEGACY_SCHEMA_ATTRIBUTE
    )
    if configured_schema is None:
        return LEGACY_SCHEMA
    if not isinstance(configured_schema, str) or not TEST_LEGACY_SCHEMA_PATTERN.fullmatch(
        configured_schema
    ):
        raise RuntimeError(
            f"{TEST_LEGACY_SCHEMA_ATTRIBUTE} is reserved for generated test schemas."
        )
    return configured_schema


def _upgrade_auth_contract(bind) -> None:
    for table, column in (
        ("eairi_clients", "created_at"),
        ("eairi_auth_users", "created_at"),
        ("eairi_client_memberships", "created_at"),
        ("eairi_client_credentials", "created_at"),
        ("eairi_client_credentials", "expires_at"),
        ("eairi_auth_sessions", "issued_at"),
        ("eairi_auth_sessions", "expires_at"),
        ("eairi_auth_sessions", "revoked_at"),
    ):
        data_type = bind.execute(
            sa.text("""
                SELECT data_type
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = :table
                  AND column_name = :column
            """),
            {"table": table, "column": column},
        ).scalar_one_or_none()
        if data_type == "timestamp without time zone":
            raise RuntimeError(
                "Cannot safely migrate timezone-naive authentication timestamp "
                f"{table}.{column}; determine its source timezone and convert it "
                "explicitly before retrying."
            )

    _replace_unique_constraint(
        bind,
        table="eairi_auth_users",
        columns=("issuer", "subject"),
        constraint="uq_eairi_auth_user_identity",
    )
    _replace_single_column_check(
        bind,
        table="eairi_client_memberships",
        column="role",
        constraint="eairi_client_memberships_role_check",
        expression=(
            "role IN ('PLATFORM_ADMIN', 'ADMIN', 'CLIENT_ADMIN', 'CLIENT_USER', "
            "'OWNER', 'SUBMITTER', 'VIEWER')"
        ),
    )
    _replace_single_column_check(
        bind,
        table="eairi_client_credentials",
        column="auth_method",
        constraint="eairi_client_credentials_auth_method_check",
        expression="auth_method IN ('PASSWORD', 'CLIENT_SECRET', 'MTLS', 'SFTP_SSH')",
    )
    _replace_single_column_check(
        bind,
        table="eairi_client_credentials",
        column="status",
        constraint="eairi_client_credentials_status_check",
        expression="status IN ('ACTIVE', 'DISABLED', 'REVOKED')",
    )

    _drop_session_window_checks(bind)
    _drop_session_identity_checks(bind)
    _drop_session_foreign_keys(bind)
    _replace_foreign_keys(
        bind,
        table="eairi_client_memberships",
        constraints=(
            (
                "eairi_client_memberships_client_id_fkey",
                "FOREIGN KEY (client_id) REFERENCES eairi_clients(client_id) "
                "ON DELETE RESTRICT",
            ),
            (
                "eairi_client_memberships_user_id_fkey",
                "FOREIGN KEY (user_id) REFERENCES eairi_auth_users(user_id) "
                "ON DELETE RESTRICT",
            ),
        ),
    )
    _replace_foreign_keys(
        bind,
        table="eairi_client_credentials",
        constraints=(
            (
                "eairi_client_credentials_client_id_fkey",
                "FOREIGN KEY (client_id) REFERENCES eairi_clients(client_id) "
                "ON DELETE RESTRICT",
            ),
        ),
    )
    _replace_unique_constraint(
        bind,
        table="eairi_client_credentials",
        columns=("client_id", "credential_ref"),
        constraint="uq_eairi_client_credential_ref",
        drop_supersets=True,
    )
    _replace_unique_constraint(
        bind,
        table="eairi_client_credentials",
        columns=("credential_id", "client_id"),
        constraint="eairi_client_credentials_credential_id_client_id_key",
    )
    _replace_unique_constraint(
        bind,
        table="eairi_auth_sessions",
        columns=("session_id", "client_id"),
        constraint="eairi_auth_sessions_session_id_client_id_key",
    )
    _replace_unique_constraint(
        bind,
        table="eairi_auth_sessions",
        columns=("session_token_hash",),
        constraint="eairi_auth_sessions_session_token_hash_key",
    )
    for table, column, default in (
        ("eairi_clients", "status", "'ACTIVE'"),
        ("eairi_clients", "created_at", "CURRENT_TIMESTAMP"),
        ("eairi_auth_users", "status", "'ACTIVE'"),
        ("eairi_auth_users", "created_at", "CURRENT_TIMESTAMP"),
        ("eairi_client_memberships", "status", "'ACTIVE'"),
        ("eairi_client_memberships", "created_at", "CURRENT_TIMESTAMP"),
        ("eairi_client_credentials", "status", "'ACTIVE'"),
        ("eairi_client_credentials", "created_at", "CURRENT_TIMESTAMP"),
        ("eairi_auth_sessions", "issued_at", "CURRENT_TIMESTAMP"),
    ):
        bind.execute(sa.text(
            f"ALTER TABLE {table} ALTER COLUMN {column} SET DEFAULT {default}"
        ))

    bind.execute(sa.text("""
        ALTER TABLE eairi_auth_sessions
        ADD CONSTRAINT eairi_auth_sessions_check
        CHECK (expires_at > issued_at)
    """))
    _add_session_foreign_keys(bind)
    bind.execute(sa.text("""
        ALTER TABLE eairi_auth_sessions
        ADD CONSTRAINT eairi_auth_sessions_check1
        CHECK ((user_id IS NOT NULL AND credential_id IS NULL)
            OR (user_id IS NULL AND credential_id IS NOT NULL))
    """))


def _replace_unique_constraint(
    bind,
    *,
    table: str,
    columns: tuple[str, ...],
    constraint: str,
    drop_supersets: bool = False,
) -> None:
    column_values = ", ".join(f"'{column}'" for column in columns)
    bind.execute(sa.text(f"""
        DO $$
        DECLARE
            target_attnums SMALLINT[];
            old_unique RECORD;
        BEGIN
            SELECT array_agg(attnum ORDER BY array_position(
                ARRAY[{column_values}]::TEXT[], attname
            )) INTO target_attnums
            FROM pg_attribute
            WHERE attrelid = '{table}'::regclass
              AND attname = ANY(ARRAY[{column_values}]::TEXT[])
              AND NOT attisdropped;
            FOR old_unique IN
                SELECT conname, conkey
                FROM pg_constraint
                WHERE conrelid = '{table}'::regclass
                  AND contype = 'u'
                  AND (
                    conname = '{constraint}' OR
                    conkey = target_attnums OR
                    ({'TRUE' if drop_supersets else 'FALSE'}
                     AND conkey @> target_attnums)
                  )
            LOOP
                IF old_unique.conname <> '{constraint}'
                   OR old_unique.conkey <> target_attnums THEN
                    EXECUTE format(
                        'ALTER TABLE {table} DROP CONSTRAINT %I',
                        old_unique.conname
                    );
                END IF;
            END LOOP;
        END $$
    """))
    has_canonical = bind.execute(sa.text(f"""
        SELECT EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = '{table}'::regclass
              AND conname = '{constraint}'
              AND contype = 'u'
              AND conkey = ARRAY(
                  SELECT attnum FROM pg_attribute
                  WHERE attrelid = '{table}'::regclass
                    AND attname = ANY(ARRAY[{column_values}]::TEXT[])
                    AND NOT attisdropped
                  ORDER BY array_position(
                      ARRAY[{column_values}]::TEXT[], attname
                  )
              )::SMALLINT[]
        )
    """)).scalar_one()
    if not has_canonical:
        bind.execute(sa.text(
            f"ALTER TABLE {table} ADD CONSTRAINT {constraint} "
            f"UNIQUE ({', '.join(columns)})"
        ))


def _replace_single_column_check(
    bind,
    *,
    table: str,
    column: str,
    constraint: str,
    expression: str,
) -> None:
    bind.execute(sa.text(f"""
        DO $$
        DECLARE
            attribute_number SMALLINT;
            old_check RECORD;
        BEGIN
            SELECT attnum INTO attribute_number
            FROM pg_attribute
            WHERE attrelid = '{table}'::regclass
              AND attname = '{column}'
              AND NOT attisdropped;
            FOR old_check IN
                SELECT conname FROM pg_constraint
                WHERE conrelid = '{table}'::regclass
                  AND contype = 'c'
                  AND conkey = ARRAY[attribute_number]::SMALLINT[]
            LOOP
                EXECUTE format(
                    'ALTER TABLE {table} DROP CONSTRAINT %I',
                    old_check.conname
                );
            END LOOP;
        END $$
    """))
    bind.execute(sa.text(
        f"ALTER TABLE {table} ADD CONSTRAINT {constraint} CHECK ({expression})"
    ))


def _drop_session_window_checks(bind) -> None:
    bind.execute(sa.text("""
        DO $$
        DECLARE
            issued_number SMALLINT;
            expires_number SMALLINT;
            old_check RECORD;
        BEGIN
            SELECT attnum INTO issued_number FROM pg_attribute
            WHERE attrelid = 'eairi_auth_sessions'::regclass
              AND attname = 'issued_at' AND NOT attisdropped;
            SELECT attnum INTO expires_number FROM pg_attribute
            WHERE attrelid = 'eairi_auth_sessions'::regclass
              AND attname = 'expires_at' AND NOT attisdropped;
            FOR old_check IN
                SELECT conname FROM pg_constraint
                WHERE conrelid = 'eairi_auth_sessions'::regclass
                  AND contype = 'c'
                  AND issued_number = ANY(conkey)
                  AND expires_number = ANY(conkey)
            LOOP
                EXECUTE format(
                    'ALTER TABLE eairi_auth_sessions DROP CONSTRAINT %I',
                    old_check.conname
                );
            END LOOP;
        END $$
    """))
def _drop_session_identity_checks(bind) -> None:
    bind.execute(sa.text("""
        DO $$
        DECLARE
            user_number SMALLINT;
            credential_number SMALLINT;
            old_check RECORD;
        BEGIN
            SELECT attnum INTO user_number FROM pg_attribute
            WHERE attrelid = 'eairi_auth_sessions'::regclass
              AND attname = 'user_id' AND NOT attisdropped;
            SELECT attnum INTO credential_number FROM pg_attribute
            WHERE attrelid = 'eairi_auth_sessions'::regclass
              AND attname = 'credential_id' AND NOT attisdropped;
            FOR old_check IN
                SELECT conname FROM pg_constraint
                WHERE conrelid = 'eairi_auth_sessions'::regclass
                  AND contype = 'c'
                  AND user_number = ANY(conkey)
                  AND credential_number = ANY(conkey)
            LOOP
                EXECUTE format(
                    'ALTER TABLE eairi_auth_sessions DROP CONSTRAINT %I',
                    old_check.conname
                );
            END LOOP;
        END $$
    """))


def _drop_session_foreign_keys(bind) -> None:
    bind.execute(sa.text("""
        DO $$
        DECLARE old_foreign_key RECORD;
        BEGIN
            FOR old_foreign_key IN
                SELECT conname FROM pg_constraint
                WHERE conrelid = 'eairi_auth_sessions'::regclass
                  AND contype = 'f'
            LOOP
                EXECUTE format(
                    'ALTER TABLE eairi_auth_sessions DROP CONSTRAINT %I',
                    old_foreign_key.conname
                );
            END LOOP;
        END $$
    """))
def _add_session_foreign_keys(bind) -> None:
    for constraint, sql in (
        (
            "eairi_auth_sessions_client_id_fkey",
            "FOREIGN KEY (client_id) REFERENCES eairi_clients(client_id) "
            "ON DELETE RESTRICT",
        ),
        (
            "eairi_auth_sessions_user_id_fkey",
            "FOREIGN KEY (user_id) REFERENCES eairi_auth_users(user_id) "
            "ON DELETE RESTRICT",
        ),
        (
            "eairi_auth_sessions_credential_id_fkey",
            "FOREIGN KEY (credential_id) "
            "REFERENCES eairi_client_credentials(credential_id) ON DELETE RESTRICT",
        ),
        (
            "eairi_auth_sessions_client_id_user_id_fkey",
            "FOREIGN KEY (client_id, user_id) "
            "REFERENCES eairi_client_memberships(client_id, user_id) "
            "ON DELETE RESTRICT",
        ),
        (
            "eairi_auth_sessions_credential_id_client_id_fkey",
            "FOREIGN KEY (credential_id, client_id) "
            "REFERENCES eairi_client_credentials(credential_id, client_id) "
            "ON DELETE RESTRICT",
        ),
    ):
        bind.execute(sa.text(
            f"ALTER TABLE eairi_auth_sessions "
            f"ADD CONSTRAINT {constraint} {sql}"
        ))


def _replace_foreign_keys(
    bind,
    *,
    table: str,
    constraints: tuple[tuple[str, str], ...],
) -> None:
    bind.execute(sa.text(f"""
        DO $$
        DECLARE old_foreign_key RECORD;
        BEGIN
            FOR old_foreign_key IN
                SELECT conname FROM pg_constraint
                WHERE conrelid = '{table}'::regclass AND contype = 'f'
            LOOP
                EXECUTE format(
                    'ALTER TABLE {table} DROP CONSTRAINT %I',
                    old_foreign_key.conname
                );
            END LOOP;
        END $$
    """))
    for constraint, sql in constraints:
        bind.execute(sa.text(
            f"ALTER TABLE {table} ADD CONSTRAINT {constraint} {sql}"
        ))


def _rename_published_submission_tables() -> None:
    op.rename_table("eairi_submissions", "eairi_transaction_submissions")
    op.rename_table(
        "eairi_submission_items", "eairi_transaction_submission_items"
    )
    bind = op.get_bind()
    for old_name, new_name in (
        (
            "ix_eairi_submissions_client_created",
            "ix_eairi_transaction_submissions_client_created",
        ),
        (
            "ix_eairi_submissions_status_created",
            "ix_eairi_transaction_submissions_status_created",
        ),
        (
            "ix_eairi_submission_items_message",
            "ix_eairi_transaction_submission_items_message",
        ),
    ):
        bind.execute(sa.text(
            f"ALTER INDEX {old_name} RENAME TO {new_name}"
        ))
    for table, old_name, new_name in (
        (
            "eairi_transaction_submissions",
            "eairi_submissions_pkey",
            "eairi_transaction_submissions_pkey",
        ),
        (
            "eairi_transaction_submission_items",
            "eairi_submission_items_pkey",
            "eairi_transaction_submission_items_pkey",
        ),
        (
            "eairi_transaction_submission_items",
            "eairi_submission_items_submission_id_fkey",
            "eairi_transaction_submission_items_submission_id_fkey",
        ),
        (
            "eairi_transaction_submissions",
            "ck_eairi_submission_source",
            "ck_eairi_transaction_submission_source",
        ),
        (
            "eairi_transaction_submissions",
            "ck_eairi_submission_format",
            "ck_eairi_transaction_submission_format",
        ),
        (
            "eairi_transaction_submissions",
            "ck_eairi_submission_status",
            "ck_eairi_transaction_submission_status",
        ),
        (
            "eairi_transaction_submissions",
            "ck_eairi_submission_counts",
            "ck_eairi_transaction_submission_counts",
        ),
        (
            "eairi_transaction_submissions",
            "eairi_submissions_storage_key_key",
            "eairi_transaction_submissions_storage_key_key",
        ),
        (
            "eairi_transaction_submission_items",
            "ck_eairi_submission_item_row",
            "ck_eairi_transaction_submission_item_row",
        ),
        (
            "eairi_transaction_submission_items",
            "ck_eairi_submission_item_status",
            "ck_eairi_transaction_submission_item_status",
        ),
    ):
        bind.execute(sa.text(
            f"ALTER TABLE {table} RENAME CONSTRAINT {old_name} TO {new_name}"
        ))


def _reject_unmoved_legacy_tables(
    bind, application_schema: str, legacy_schema: str
) -> None:
    obsolete_names = {
        f"eairi_legacy_{table_name.removeprefix('eairi_')}"
        for table_name in LEGACY_TABLES
    }
    application_tables = set(bind.execute(sa.text("""
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = :schema
          AND table_type = 'BASE TABLE'
    """), {"schema": application_schema}).scalars())
    legacy_tables = set(bind.execute(sa.text("""
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = :schema
          AND table_type = 'BASE TABLE'
    """), {"schema": legacy_schema}).scalars())
    old_layout = obsolete_names & (application_tables | legacy_tables)
    still_legacy = {
        "eairi_submission_files",
        "eairi_submission_jobs",
        "eairi_submission_records",
        "eairi_submission_events",
    } & application_tables
    if old_layout:
        raise RuntimeError(
            "Found the obsolete same-schema eairi_legacy_* layout; "
            "reconcile it into eairi_legacy before upgrading."
        )
    if still_legacy:
        raise RuntimeError(
            "Legacy submission tables remain in the application schema. "
            "Run the compatibility preparation procedure before upgrading."
        )


def _legacy_tables_present(
    bind, legacy_schema: str = LEGACY_SCHEMA
) -> set[str]:
    return set(bind.execute(sa.text("""
        SELECT table_name FROM information_schema.tables
        WHERE table_schema = :schema
          AND table_type = 'BASE TABLE'
          AND table_name = ANY(:names)
    """), {
        "schema": legacy_schema,
        "names": list(LEGACY_TABLES),
    }).scalars())


def _validate_legacy_submission_family(
    bind, family_schema: str, application_schema: str
) -> None:
    canonical_schema = f"eairi_legacy_expected_{uuid4().hex}"
    preparer = bind.dialect.identifier_preparer
    quoted_schema = preparer.quote(canonical_schema)
    bind.execute(sa.text(f"CREATE SCHEMA {quoted_schema}"))
    operations = Operations(MigrationContext.configure(bind))
    _create_legacy_submission_family(
        application_schema,
        legacy_schema=canonical_schema,
        operations=operations,
    )

    canonical = _legacy_family_signature(
        bind, canonical_schema, application_schema
    )
    existing = _legacy_family_signature(
        bind, family_schema, application_schema
    )
    differences = {
        table_name: sorted(
            category
            for category in canonical[table_name]
            if canonical[table_name][category] != existing[table_name][category]
        )
        for table_name in LEGACY_TABLES
    }
    differences = {
        table_name: categories
        for table_name, categories in differences.items()
        if categories
    }
    bind.execute(sa.text(f"DROP SCHEMA {quoted_schema} CASCADE"))
    if differences:
        detail = "; ".join(
            f"{table_name}: {', '.join(categories)}"
            for table_name, categories in sorted(differences.items())
        )
        raise RuntimeError(
            f"{family_schema} does not match the canonical submission schema "
            f"({detail})."
        )


def _legacy_family_signature(
    bind, schema: str, application_schema: str
) -> dict[str, dict[str, tuple]]:
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names(schema=schema))
    family_tables = tables & set(LEGACY_TABLES)
    if (
        family_tables != set(LEGACY_TABLES)
        or (schema != application_schema and tables != set(LEGACY_TABLES))
    ):
        raise RuntimeError(
            f"Expected the canonical legacy table family in {schema}; "
            f"found {sorted(family_tables)}."
        )

    signature = {}
    for table_name in LEGACY_TABLES:
        columns = inspector.get_columns(table_name, schema=schema)
        primary_key = inspector.get_pk_constraint(table_name, schema=schema)
        unique_constraints = inspector.get_unique_constraints(
            table_name, schema=schema
        )
        checks = inspector.get_check_constraints(table_name, schema=schema)
        foreign_keys = inspector.get_foreign_keys(table_name, schema=schema)
        indexes = inspector.get_indexes(table_name, schema=schema)

        column_signature = tuple(sorted(
            (
                column["name"],
                _normalize_sql(column["type"]),
                column["nullable"],
                _normalize_sql(column.get("default")),
                _freeze_catalog_value(column.get("identity")),
                _freeze_catalog_value(column.get("computed")),
            )
            for column in columns
        ))
        primary_key_signature = (
            primary_key.get("name"),
            tuple(primary_key.get("constrained_columns") or ()),
            _freeze_catalog_value(primary_key.get("deferrable")),
            _freeze_catalog_value(primary_key.get("initially")),
            _freeze_catalog_value(primary_key.get("dialect_options") or {}),
        )
        unique_signature = _sorted_catalog_signatures(
            (
                constraint.get("name"),
                tuple(constraint.get("column_names") or ()),
                _freeze_catalog_value(constraint.get("deferrable")),
                _freeze_catalog_value(constraint.get("initially")),
                _freeze_catalog_value(constraint.get("dialect_options") or {}),
            )
            for constraint in unique_constraints
        )
        check_signature = _sorted_catalog_signatures(
            (
                constraint.get("name"),
                _normalize_sql(constraint.get("sqltext")),
                _freeze_catalog_value(constraint.get("options") or {}),
                _freeze_catalog_value(constraint.get("dialect_options") or {}),
            )
            for constraint in checks
        )

        foreign_key_signatures = []
        for foreign_key in foreign_keys:
            referred_table = foreign_key["referred_table"]
            referred_schema = foreign_key.get("referred_schema")
            if referred_schema is None:
                referred_schema = (
                    schema if referred_table in LEGACY_TABLES else application_schema
                )
            if referred_table in LEGACY_TABLES and referred_schema == schema:
                referred_schema = "<legacy>"
            foreign_key_signatures.append((
                foreign_key.get("name"),
                tuple(foreign_key["constrained_columns"]),
                referred_schema,
                referred_table,
                tuple(foreign_key["referred_columns"]),
                _freeze_catalog_value(foreign_key.get("options") or {}),
            ))

        index_signature = _sorted_catalog_signatures(
            (
                index.get("name"),
                index.get("unique"),
                tuple(index.get("column_names") or ()),
                tuple(index.get("expressions") or ()),
                _freeze_catalog_value(index.get("column_sorting") or {}),
                _freeze_catalog_value(index.get("dialect_options") or {}),
            )
            for index in indexes
            if not index.get("duplicates_constraint")
        )
        signature[table_name] = {
            "columns": column_signature,
            "primary key": primary_key_signature,
            "unique constraints": unique_signature,
            "check constraints": check_signature,
            "indexes": index_signature,
            "foreign keys": _sorted_catalog_signatures(foreign_key_signatures),
        }
    return signature


def _normalize_sql(value) -> str | None:
    if value is None:
        return None
    return " ".join(str(value).strip().split())


def _freeze_catalog_value(value):
    if isinstance(value, dict):
        return tuple(sorted(
            (key, _freeze_catalog_value(item))
            for key, item in value.items()
        ))
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_catalog_value(item) for item in value)
    return _normalize_sql(value) if isinstance(value, str) else value


def _sorted_catalog_signatures(values) -> tuple:
    return tuple(sorted(values, key=repr))


def _create_legacy_submission_family(
    application_schema: str,
    *,
    legacy_schema: str = LEGACY_SCHEMA,
    operations=None,
) -> None:
    op = operations or globals()["op"]
    preparer = op.get_bind().dialect.identifier_preparer
    quoted_legacy_schema = preparer.quote(legacy_schema)
    op.execute(sa.text(f"CREATE SCHEMA IF NOT EXISTS {quoted_legacy_schema}"))
    op.create_table(
        "eairi_submissions",
        sa.Column("submission_id", sa.String(36), nullable=False),
        sa.Column("client_id", sa.String(36), nullable=False),
        sa.Column("session_id", sa.String(36), nullable=False),
        sa.Column("channel", sa.String(12), nullable=False),
        sa.Column("client_submission_ref", sa.String(255)),
        sa.Column("idempotency_key", sa.String(255), nullable=False),
        sa.Column("request_fingerprint", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False,
        ),
        sa.Column("queued_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint(
            "submission_id", name="eairi_submissions_pkey"
        ),
        sa.UniqueConstraint(
            "client_id", "submission_id",
            name="eairi_submissions_client_id_submission_id_key",
        ),
        sa.UniqueConstraint(
            "client_id", "idempotency_key",
            name="eairi_submissions_client_id_idempotency_key_key",
        ),
        sa.ForeignKeyConstraint(
            ["session_id", "client_id"],
            [f"{application_schema}.eairi_auth_sessions.session_id",
             f"{application_schema}.eairi_auth_sessions.client_id"],
            name="eairi_submissions_session_id_client_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "channel IN ('PORTAL', 'API', 'SFTP')",
            name="eairi_submissions_channel_check",
        ),
        sa.CheckConstraint(
            "status IN ('AWAITING_UPLOAD', 'QUEUED', 'PROCESSING', "
            "'RETRY_WAIT', 'COMPLETED', 'PARTIALLY_COMPLETED', 'REJECTED', "
            "'FAILED', 'CANCELLED')",
            name="eairi_submissions_status_check",
        ),
        sa.CheckConstraint(
            "length(request_fingerprint) = 64",
            name="eairi_submissions_request_fingerprint_check",
        ),
        sa.CheckConstraint(
            "((status IN ('COMPLETED', 'PARTIALLY_COMPLETED', 'REJECTED', "
            "'FAILED', 'CANCELLED') AND finished_at IS NOT NULL) OR "
            "(status NOT IN ('COMPLETED', 'PARTIALLY_COMPLETED', 'REJECTED', "
            "'FAILED', 'CANCELLED') AND finished_at IS NULL))",
            name="eairi_submissions_check",
        ),
        schema=legacy_schema,
    )
    op.execute(sa.text(
        "CREATE INDEX ix_eairi_submission_client_created "
        f"ON {quoted_legacy_schema}.eairi_submissions "
        "(client_id, created_at DESC)"
    ))
    op.create_index(
        "uq_eairi_submission_client_ref",
        "eairi_submissions",
        ["client_id", "client_submission_ref"],
        unique=True,
        postgresql_where=sa.text("client_submission_ref IS NOT NULL"),
        schema=legacy_schema,
    )

    op.create_table(
        "eairi_submission_files",
        sa.Column("submission_file_id", sa.String(36), nullable=False),
        sa.Column("client_id", sa.String(36), nullable=False),
        sa.Column("submission_id", sa.String(36), nullable=False),
        sa.Column("parent_file_id", sa.String(36)),
        sa.Column("original_filename", sa.Text(), nullable=False),
        sa.Column("archive_entry_path", sa.Text()),
        sa.Column("object_key", sa.Text(), nullable=False),
        sa.Column("object_version", sa.Text()),
        sa.Column("expected_sha256", sa.String(64), nullable=False),
        sa.Column("verified_sha256", sa.String(64)),
        sa.Column("expected_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("stored_size_bytes", sa.BigInteger()),
        sa.Column("detected_format", sa.String(8)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error_code", sa.String(100)),
        sa.Column("error_message", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.PrimaryKeyConstraint(
            "submission_file_id", name="eairi_submission_files_pkey"
        ),
        sa.UniqueConstraint("object_key", name="eairi_submission_files_object_key_key"),
        sa.UniqueConstraint(
            "client_id", "submission_id", "submission_file_id",
            name="eairi_submission_files_client_id_submission_id_submission_f_key",
        ),
        sa.UniqueConstraint(
            "submission_id", "submission_file_id",
            name="eairi_submission_files_submission_id_submission_file_id_key",
        ),
        sa.ForeignKeyConstraint(
            ["client_id", "submission_id"],
            [f"{legacy_schema}.eairi_submissions.client_id",
             f"{legacy_schema}.eairi_submissions.submission_id"],
            name="eairi_submission_files_client_id_submission_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["client_id", "submission_id", "parent_file_id"],
            [f"{legacy_schema}.eairi_submission_files.client_id",
             f"{legacy_schema}.eairi_submission_files.submission_id",
             f"{legacy_schema}.eairi_submission_files.submission_file_id"],
            name="eairi_submission_files_client_id_submission_id_parent_file_fkey",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "(parent_file_id IS NULL AND archive_entry_path IS NULL) OR "
            "(parent_file_id IS NOT NULL AND archive_entry_path IS NOT NULL)",
            name="eairi_submission_files_check",
        ),
        sa.CheckConstraint(
            "status NOT IN ('STORED', 'SCANNING', 'EXTRACTING', 'PARSING', "
            "'COMPLETED', 'PARTIAL') OR (object_version IS NOT NULL AND "
            "verified_sha256 = expected_sha256 AND "
            "stored_size_bytes = expected_size_bytes)",
            name="eairi_submission_files_check1",
        ),
        sa.CheckConstraint(
            "detected_format IN ('CSV', 'XML', 'ZIP')",
            name="eairi_submission_files_detected_format_check",
        ),
        sa.CheckConstraint(
            "length(expected_sha256) = 64",
            name="eairi_submission_files_expected_sha256_check",
        ),
        sa.CheckConstraint(
            "expected_size_bytes > 0",
            name="eairi_submission_files_expected_size_bytes_check",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING_UPLOAD', 'STORED', 'SCANNING', 'EXTRACTING', "
            "'PARSING', 'COMPLETED', 'PARTIAL', 'REJECTED', 'FAILED')",
            name="eairi_submission_files_status_check",
        ),
        schema=legacy_schema,
    )

    op.create_table(
        "eairi_submission_jobs",
        sa.Column("job_id", sa.String(36), nullable=False),
        sa.Column("client_id", sa.String(36), nullable=False),
        sa.Column("submission_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(16), server_default="QUEUED", nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("lease_owner", sa.String(128)),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True)),
        sa.Column(
            "fencing_token",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("checkpoint_file_id", sa.String(36)),
        sa.Column("checkpoint_record_no", sa.BigInteger()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("last_error_code", sa.String(100)),
        sa.Column("last_error_message", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.PrimaryKeyConstraint("job_id", name="eairi_submission_jobs_pkey"),
        sa.UniqueConstraint(
            "submission_id", name="eairi_submission_jobs_submission_id_key"
        ),
        sa.UniqueConstraint(
            "client_id", "submission_id", "job_id",
            name="uq_eairi_submission_job_event_ref",
        ),
        sa.UniqueConstraint(
            "job_id", "client_id", "submission_id",
            name="uq_submission_job_client_submission",
        ),
        sa.ForeignKeyConstraint(
            ["client_id", "submission_id"],
            [f"{legacy_schema}.eairi_submissions.client_id",
             f"{legacy_schema}.eairi_submissions.submission_id"],
            name="eairi_submission_jobs_client_id_submission_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["submission_id", "checkpoint_file_id"],
            [f"{legacy_schema}.eairi_submission_files.submission_id",
             f"{legacy_schema}.eairi_submission_files.submission_file_id"],
            name="eairi_submission_jobs_submission_id_checkpoint_file_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0 AND attempt_count <= max_attempts",
            name="eairi_submission_jobs_check",
        ),
        sa.CheckConstraint(
            "((status = 'QUEUED' AND attempt_count = 0 AND lease_owner IS NULL "
            "AND lease_expires_at IS NULL AND heartbeat_at IS NULL "
            "AND finished_at IS NULL) OR (status = 'RUNNING' AND attempt_count > 0 "
            "AND lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL "
            "AND heartbeat_at IS NOT NULL AND finished_at IS NULL) OR "
            "(status = 'RETRY_WAIT' AND attempt_count > 0 AND lease_owner IS NULL "
            "AND lease_expires_at IS NULL AND heartbeat_at IS NULL "
            "AND finished_at IS NULL AND last_error_code IS NOT NULL) OR "
            "(status IN ('COMPLETED', 'FAILED', 'CANCELLED') AND lease_owner IS NULL "
            "AND lease_expires_at IS NULL AND heartbeat_at IS NULL "
            "AND finished_at IS NOT NULL))",
            name="eairi_submission_jobs_check1",
        ),
        sa.CheckConstraint(
            "fencing_token >= 0",
            name="eairi_submission_jobs_fencing_token_check",
        ),
        sa.CheckConstraint(
            "max_attempts > 0",
            name="eairi_submission_jobs_max_attempts_check",
        ),
        sa.CheckConstraint(
            "status IN ('QUEUED', 'RUNNING', 'RETRY_WAIT', 'COMPLETED', "
            "'FAILED', 'CANCELLED')",
            name="eairi_submission_jobs_status_check",
        ),
        schema=legacy_schema,
    )
    op.create_index(
        "ix_eairi_submission_job_claimable",
        "eairi_submission_jobs",
        ["available_at", "created_at", "job_id"],
        postgresql_where=sa.text("status IN ('QUEUED', 'RETRY_WAIT')"),
        schema=legacy_schema,
    )
    op.create_index(
        "ix_eairi_submission_job_expired_lease",
        "eairi_submission_jobs",
        ["lease_expires_at"],
        postgresql_where=sa.text("status = 'RUNNING'"),
        schema=legacy_schema,
    )

    op.create_table(
        "eairi_submission_records",
        sa.Column("submission_record_id", sa.String(36), nullable=False),
        sa.Column("client_id", sa.String(36), nullable=False),
        sa.Column("submission_id", sa.String(36), nullable=False),
        sa.Column("submission_file_id", sa.String(36), nullable=False),
        sa.Column("source_record_number", sa.BigInteger(), nullable=False),
        sa.Column("source_locator", sa.Text(), nullable=False),
        sa.Column("raw_record_sha256", sa.String(64), nullable=False),
        sa.Column("record_fingerprint", sa.String(64)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("canonical_payload", postgresql.JSONB()),
        sa.Column("message_id", sa.Integer()),
        sa.Column("validation_status", sa.String(8)),
        sa.Column("parse_error_code", sa.String(100)),
        sa.Column("parse_error_message", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.PrimaryKeyConstraint(
            "submission_record_id", name="eairi_submission_records_pkey"
        ),
        sa.UniqueConstraint("message_id", name="eairi_submission_records_message_id_key"),
        sa.UniqueConstraint(
            "submission_file_id", "source_record_number",
            name="eairi_submission_records_submission_file_id_source_record_n_key",
        ),
        sa.ForeignKeyConstraint(
            ["client_id", "submission_id", "submission_file_id"],
            [f"{legacy_schema}.eairi_submission_files.client_id",
             f"{legacy_schema}.eairi_submission_files.submission_id",
             f"{legacy_schema}.eairi_submission_files.submission_file_id"],
            name="eairi_submission_records_client_id_submission_id_submissio_fkey",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["message_id"],
            [f"{application_schema}.eairi_messages.id"],
            name="eairi_submission_records_message_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "((status = 'PARSED' AND canonical_payload IS NOT NULL AND "
            "message_id IS NULL AND validation_status IS NULL AND "
            "parse_error_code IS NULL) OR (status = 'PARSE_FAILED' AND "
            "canonical_payload IS NULL AND message_id IS NULL AND "
            "validation_status IS NULL AND parse_error_code IS NOT NULL) OR "
            "(status = 'VALIDATED' AND canonical_payload IS NULL AND "
            "message_id IS NOT NULL AND validation_status IS NOT NULL AND "
            "parse_error_code IS NULL))",
            name="eairi_submission_records_check",
        ),
        sa.CheckConstraint(
            "length(raw_record_sha256) = 64",
            name="eairi_submission_records_raw_record_sha256_check",
        ),
        sa.CheckConstraint(
            "source_record_number > 0",
            name="eairi_submission_records_source_record_number_check",
        ),
        sa.CheckConstraint(
            "status IN ('PARSED', 'PARSE_FAILED', 'VALIDATED')",
            name="eairi_submission_records_status_check",
        ),
        sa.CheckConstraint(
            "validation_status IN ('VALID', 'INVALID')",
            name="eairi_submission_records_validation_status_check",
        ),
        schema=legacy_schema,
    )

    op.create_table(
        "eairi_submission_events",
        sa.Column(
            "event_id", sa.BigInteger(),
            sa.Identity(always=True, start=1, increment=1),
            nullable=False,
        ),
        sa.Column("client_id", sa.String(36), nullable=False),
        sa.Column("submission_id", sa.String(36), nullable=False),
        sa.Column("submission_file_id", sa.String(36)),
        sa.Column("job_id", sa.String(36)),
        sa.Column("actor_session_id", sa.String(36)),
        sa.Column("actor_type", sa.String(12), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("from_status", sa.String(24)),
        sa.Column("to_status", sa.String(24)),
        sa.Column("error_code", sa.String(100)),
        sa.Column("details", postgresql.JSONB(),
                  server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True),
                  server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.PrimaryKeyConstraint("event_id", name="eairi_submission_events_pkey"),
        sa.ForeignKeyConstraint(
            ["actor_session_id", "client_id"],
            [f"{application_schema}.eairi_auth_sessions.session_id",
             f"{application_schema}.eairi_auth_sessions.client_id"],
            name="eairi_submission_events_actor_session_id_client_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["client_id", "submission_id"],
            [f"{legacy_schema}.eairi_submissions.client_id",
             f"{legacy_schema}.eairi_submissions.submission_id"],
            name="eairi_submission_events_client_id_submission_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["client_id", "submission_id", "job_id"],
            [f"{legacy_schema}.eairi_submission_jobs.client_id",
             f"{legacy_schema}.eairi_submission_jobs.submission_id",
             f"{legacy_schema}.eairi_submission_jobs.job_id"],
            name="eairi_submission_events_client_id_submission_id_job_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["client_id", "submission_id", "submission_file_id"],
            [f"{legacy_schema}.eairi_submission_files.client_id",
             f"{legacy_schema}.eairi_submission_files.submission_id",
             f"{legacy_schema}.eairi_submission_files.submission_file_id"],
            name="eairi_submission_events_client_id_submission_id_submission_fkey",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "actor_type IN ('USER', 'CLIENT', 'WORKER', 'SYSTEM')",
            name="eairi_submission_events_actor_type_check",
        ),
        schema=legacy_schema,
    )
    op.create_index(
        "ix_eairi_submission_event_history",
        "eairi_submission_events",
        ["submission_id", "event_id"],
        schema=legacy_schema,
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_rows = bind.execute(sa.text("""
        SELECT EXISTS (
            SELECT 1 FROM eairi_transaction_submissions
        ) OR EXISTS (
            SELECT 1 FROM eairi_transaction_submission_items
        )
    """)).scalar_one()
    if has_rows:
        raise RuntimeError(
            "Transaction submission migration cannot be downgraded while new "
            "submission data exists."
        )

    bind.execute(sa.text(
        "ALTER INDEX ix_eairi_transaction_submission_items_message "
        "RENAME TO ix_eairi_submission_items_message"
    ))
    bind.execute(sa.text(
        "ALTER INDEX ix_eairi_transaction_submissions_status_created "
        "RENAME TO ix_eairi_submissions_status_created"
    ))
    bind.execute(sa.text(
        "ALTER INDEX ix_eairi_transaction_submissions_client_created "
        "RENAME TO ix_eairi_submissions_client_created"
    ))
    for table, current_name, published_name in (
        (
            "eairi_transaction_submissions",
            "ck_eairi_transaction_submission_source",
            "ck_eairi_submission_source",
        ),
        (
            "eairi_transaction_submissions",
            "ck_eairi_transaction_submission_format",
            "ck_eairi_submission_format",
        ),
        (
            "eairi_transaction_submissions",
            "ck_eairi_transaction_submission_status",
            "ck_eairi_submission_status",
        ),
        (
            "eairi_transaction_submissions",
            "ck_eairi_transaction_submission_counts",
            "ck_eairi_submission_counts",
        ),
        (
            "eairi_transaction_submissions",
            "eairi_transaction_submissions_pkey",
            "eairi_submissions_pkey",
        ),
        (
            "eairi_transaction_submissions",
            "eairi_transaction_submissions_storage_key_key",
            "eairi_submissions_storage_key_key",
        ),
        (
            "eairi_transaction_submission_items",
            "ck_eairi_transaction_submission_item_row",
            "ck_eairi_submission_item_row",
        ),
        (
            "eairi_transaction_submission_items",
            "ck_eairi_transaction_submission_item_status",
            "ck_eairi_submission_item_status",
        ),
        (
            "eairi_transaction_submission_items",
            "eairi_transaction_submission_items_pkey",
            "eairi_submission_items_pkey",
        ),
        (
            "eairi_transaction_submission_items",
            "eairi_transaction_submission_items_submission_id_fkey",
            "eairi_submission_items_submission_id_fkey",
        ),
    ):
        bind.execute(sa.text(
            f"ALTER TABLE {table} RENAME CONSTRAINT "
            f"{current_name} TO {published_name}"
        ))
    op.rename_table(
        "eairi_transaction_submission_items", "eairi_submission_items"
    )
    op.rename_table(
        "eairi_transaction_submissions", "eairi_submissions"
    )

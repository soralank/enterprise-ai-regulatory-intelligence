"""validate the legacy regulatory schema required by earlier revisions

Revision ID: 8fc14a74b203
Revises: d3c42f9a17b6
Create Date: 2027-01-19

"""
import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext


revision: str = "8fc14a74b203"
down_revision: str | Sequence[str] | None = "d3c42f9a17b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LEGACY_CORE_TABLE_NAMES = {
    "eairi_messages",
    "eairi_message_errors",
    "eairi_transaction_log",
    "eairi_investigations",
    "eairi_investigation_items",
}

MESSAGE_DATA_COLUMN_NAMES = (
    "raw_payload",
    "uti",
    "reporting_entity",
    "counterparty_id",
    "other_counterparty_id",
    "responsible_submitting_entity",
    "instrument_type",
    "asset_class",
    "trade_timestamp",
    "settlement_date",
    "notional_amount",
    "currency",
    "direction",
    "source_system",
    "status",
    "received_ts",
)


def _message_data_columns():
    return [
        sa.Column("raw_payload", sa.Text(), nullable=False),
        sa.Column("uti", sa.Text()),
        sa.Column("reporting_entity", sa.Text()),
        sa.Column("counterparty_id", sa.Text()),
        sa.Column("other_counterparty_id", sa.Text()),
        sa.Column("responsible_submitting_entity", sa.Text()),
        sa.Column("instrument_type", sa.Text()),
        sa.Column("asset_class", sa.Text()),
        sa.Column("trade_timestamp", sa.Date()),
        sa.Column("settlement_date", sa.Date()),
        sa.Column("notional_amount", sa.Numeric()),
        sa.Column("currency", sa.Text()),
        sa.Column("direction", sa.Text()),
        sa.Column("source_system", sa.Text()),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("received_ts", sa.DateTime(timezone=True), nullable=False),
    ]


LEGACY_METADATA = sa.MetaData()
sa.Table(
    "eairi_messages",
    LEGACY_METADATA,
    sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
    *_message_data_columns(),
    sa.CheckConstraint(
        "status IN ('VALID', 'INVALID')",
        name="ck_eairi_messages_status",
    ),
)
sa.Table(
    "eairi_message_errors",
    LEGACY_METADATA,
    sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
    sa.Column(
        "message_id",
        sa.Integer(),
        sa.ForeignKey("eairi_messages.id"),
        nullable=False,
        index=True,
    ),
    sa.Column("exception_id", sa.String(36), unique=True),
    sa.Column("error_code", sa.String(100), nullable=False),
    sa.Column("severity", sa.String(16), nullable=False),
    sa.Column("field", sa.Text()),
    sa.Column("error_description", sa.Text(), nullable=False),
    sa.Column("created_ts", sa.DateTime(timezone=True), nullable=False),
)
sa.Table(
    "eairi_transaction_log",
    LEGACY_METADATA,
    sa.Column(
        "id",
        sa.Integer(),
        sa.ForeignKey("eairi_messages.id"),
        primary_key=True,
    ),
    *_message_data_columns(),
    sa.Column(
        "is_row_current",
        sa.String(1),
        nullable=False,
        server_default="Y",
    ),
    sa.Column(
        "updated_ts",
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("CURRENT_TIMESTAMP"),
    ),
    sa.CheckConstraint(
        "is_row_current IN ('Y', 'N')",
        name="ck_eairi_transaction_log_is_row_current",
    ),
)
sa.Table(
    "eairi_investigations",
    LEGACY_METADATA,
    sa.Column("investigation_id", sa.String(36), primary_key=True),
    sa.Column(
        "message_error_id",
        sa.Integer(),
        sa.ForeignKey("eairi_message_errors.id"),
        nullable=False,
        index=True,
    ),
    sa.Column("status", sa.String(20), nullable=False),
    sa.Column("prompt_version", sa.String(100), nullable=False),
    sa.Column("likely_root_cause", sa.Text(), nullable=False),
    sa.Column("analysis", sa.Text(), nullable=False),
    sa.Column("confidence", sa.Float(), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)
sa.Table(
    "eairi_investigation_items",
    LEGACY_METADATA,
    sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
    sa.Column(
        "investigation_id",
        sa.String(36),
        sa.ForeignKey(
            "eairi_investigations.investigation_id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    ),
    sa.Column("item_type", sa.String(32), nullable=False),
    sa.Column("position", sa.Integer(), nullable=False),
    sa.Column("evidence_id", sa.Text()),
    sa.Column("title", sa.Text()),
    sa.Column("source_uri", sa.Text()),
    sa.Column("excerpt", sa.Text()),
    sa.Column("relevance", sa.Text()),
    sa.Column("content", sa.Text()),
    sa.Column("external_storage_provider", sa.String(32)),
    sa.Column("external_storage_id", sa.Text()),
    sa.CheckConstraint(
        "item_type IN ('EVIDENCE', 'EVIDENCE_REFERENCE', "
        "'RECOMMENDED_ACTION', 'UNCERTAINTY')",
        name="ck_eairi_investigation_items_type",
    ),
)


def _include_legacy_core_object(
    object_, name, type_, reflected, compare_to
) -> bool:
    if type_ == "table":
        return name in LEGACY_CORE_TABLE_NAMES

    table = getattr(object_, "table", None)
    if table is not None and table.name not in LEGACY_CORE_TABLE_NAMES:
        return False

    # Tenant ownership is added by the later authentication migration. Keep
    # this baseline validator focused on the original regulatory schema.
    if (
        type_ == "column"
        and table is not None
        and table.name == "eairi_messages"
        and name == "client_id"
    ):
        return False

    return not (
        type_ == "index"
        and name == "eairi_uq_transaction_current_identity"
        and reflected
        and compare_to is None
    )


def _include_legacy_core_name(name, type_, parent_names) -> bool:
    if type_ == "table":
        return name in LEGACY_CORE_TABLE_NAMES
    return True


def _validate_transaction_objects(connection) -> None:
    schema_name = connection.execute(
        sa.text("SELECT current_schema()")
    ).scalar_one()
    inspector = sa.inspect(connection)

    views = set(inspector.get_view_names(schema=schema_name))
    if "eairi_transaction_current" not in views:
        raise RuntimeError("Missing required view eairi_transaction_current.")

    expected_view_columns = (
        "id",
        *MESSAGE_DATA_COLUMN_NAMES,
        "is_row_current",
        "updated_ts",
    )
    actual_view_columns = tuple(
        column["name"]
        for column in inspector.get_columns(
            "eairi_transaction_current", schema=schema_name
        )
    )
    if actual_view_columns != expected_view_columns:
        raise RuntimeError(
            "The eairi_transaction_current view has incompatible columns."
        )

    index = connection.execute(
        sa.text(
            """
            SELECT
                i.indisunique,
                i.indisvalid,
                pg_get_indexdef(i.indexrelid) AS definition,
                pg_get_expr(i.indpred, i.indrelid) AS predicate
            FROM pg_index AS i
            JOIN pg_class AS index_table ON index_table.oid = i.indexrelid
            JOIN pg_class AS table_ref ON table_ref.oid = i.indrelid
            JOIN pg_namespace AS schema_ref ON schema_ref.oid = table_ref.relnamespace
            WHERE index_table.relname = 'eairi_uq_transaction_current_identity'
              AND table_ref.relname = 'eairi_transaction_log'
              AND schema_ref.nspname = current_schema()
            """
        )
    ).mappings().one_or_none()
    if index is None:
        raise RuntimeError(
            "Missing required partial unique index "
            "eairi_uq_transaction_current_identity."
        )

    normalized_index = " ".join(index["definition"].lower().split())
    normalized_predicate = (index["predicate"] or "").lower()
    if (
        not index["indisunique"]
        or not index["indisvalid"]
        or "uti" not in normalized_index
        or "counterparty_id" not in normalized_index
        or "other_counterparty_id" not in normalized_index
        or "least(" not in normalized_index
        or "greatest(" not in normalized_index
        or "is_row_current" not in normalized_predicate
        or "'y'" not in normalized_predicate
    ):
        raise RuntimeError(
            "The partial unique transaction identity index is incompatible."
        )

    trigger = connection.execute(
        sa.text(
            """
            SELECT
                pg_get_triggerdef(trigger_ref.oid) AS trigger_definition,
                pg_get_functiondef(function_ref.oid) AS function_definition
            FROM pg_trigger AS trigger_ref
            JOIN pg_class AS table_ref ON table_ref.oid = trigger_ref.tgrelid
            JOIN pg_namespace AS schema_ref ON schema_ref.oid = table_ref.relnamespace
            JOIN pg_proc AS function_ref ON function_ref.oid = trigger_ref.tgfoid
            WHERE trigger_ref.tgname = 'eairi_transaction_current_row_trigger'
              AND table_ref.relname = 'eairi_transaction_log'
              AND schema_ref.nspname = current_schema()
              AND NOT trigger_ref.tgisinternal
            """
        )
    ).mappings().one_or_none()
    if trigger is None:
        raise RuntimeError(
            "Missing required trigger eairi_transaction_current_row_trigger."
        )

    normalized_trigger = " ".join(
        trigger["trigger_definition"].lower().split()
    )
    normalized_function = " ".join(
        trigger["function_definition"].lower().split()
    )
    if (
        "before insert or update" not in normalized_trigger
        or "eairi_maintain_transaction_current_row" not in normalized_trigger
        or "pg_advisory_xact_lock" not in normalized_function
        or "new.is_row_current := 'y'" not in normalized_function
    ):
        raise RuntimeError(
            "The transaction-current trigger or function is incompatible."
        )

    view_definition = connection.execute(
        sa.text(
            """
            SELECT pg_get_viewdef(
                to_regclass(:view_name),
                true
            )
            """
        ),
        {"view_name": "eairi_transaction_current"},
    ).scalar_one()
    normalized_view = " ".join(
        view_definition.lower().replace("(", "").replace(")", "").split()
    )
    if (
        "from eairi_transaction_log" not in normalized_view
        or not re.search(
            r"where\s+is_row_current(?:\s*::\s*[a-z ]+)?\s*=\s*'y'",
            normalized_view,
        )
    ):
        raise RuntimeError("The eairi_transaction_current view is incompatible.")


def upgrade() -> None:
    connection = op.get_bind()
    if connection.dialect.name != "postgresql":
        raise RuntimeError(
            "Legacy regulatory schema validation requires PostgreSQL."
        )

    server_version = connection.execute(
        sa.text("SELECT current_setting('server_version_num')::integer")
    ).scalar_one()
    if not 170000 <= server_version < 180000:
        raise RuntimeError(
            "The supported database version for this schema is PostgreSQL 17."
        )

    migration_context = MigrationContext.configure(
        connection,
        opts={
            "compare_type": True,
            "include_name": _include_legacy_core_name,
            "include_object": _include_legacy_core_object,
        },
    )
    differences = compare_metadata(migration_context, LEGACY_METADATA)
    if differences:
        raise RuntimeError(
            "The existing legacy regulatory tables do not match the "
            f"application schema: {differences!r}"
        )

    _validate_transaction_objects(connection)


def downgrade() -> None:
    # This revision validates baseline objects that earlier revisions already
    # rely on; it does not own those objects and must not remove them.
    pass

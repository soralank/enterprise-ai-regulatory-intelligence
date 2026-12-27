"""add durable client submission tracking

Revision ID: 47c1d9a28e63
Revises: 31a7c4e8d2f1
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "47c1d9a28e63"
down_revision: Union[str, Sequence[str], None] = "31a7c4e8d2f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "eairi_submissions",
        sa.Column("submission_id", sa.String(36), primary_key=True),
        sa.Column(
            "client_id",
            sa.String(36),
            sa.ForeignKey("eairi_clients.client_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("source_channel", sa.String(16), nullable=False),
        sa.Column("file_name", sa.Text(), nullable=False),
        sa.Column("file_format", sa.String(8), nullable=False),
        sa.Column("storage_key", sa.Text(), nullable=False, unique=True),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("byte_size", sa.BigInteger(), nullable=False),
        sa.Column(
            "status",
            sa.String(16),
            server_default=sa.text("'QUEUED'"),
            nullable=False,
        ),
        sa.Column("total_rows", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("valid_rows", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("invalid_rows", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error_message", sa.Text()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("processing_started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "source_channel IN ('WEB_PORTAL', 'SFTP')",
            name="ck_eairi_submission_source",
        ),
        sa.CheckConstraint(
            "file_format IN ('CSV', 'XML', 'ZIP')",
            name="ck_eairi_submission_format",
        ),
        sa.CheckConstraint(
            "status IN ('QUEUED', 'PROCESSING', 'COMPLETED', 'FAILED')",
            name="ck_eairi_submission_status",
        ),
        sa.CheckConstraint(
            "byte_size > 0 AND total_rows >= 0 AND valid_rows >= 0 "
            "AND invalid_rows >= 0 AND valid_rows + invalid_rows <= total_rows",
            name="ck_eairi_submission_counts",
        ),
    )
    op.create_index(
        "ix_eairi_submissions_client_created",
        "eairi_submissions",
        ["client_id", "created_at", "submission_id"],
    )
    op.create_index(
        "ix_eairi_submissions_status_created",
        "eairi_submissions",
        ["status", "created_at"],
        postgresql_where=sa.text("status IN ('QUEUED', 'PROCESSING')"),
    )
    op.create_table(
        "eairi_submission_items",
        sa.Column(
            "submission_id",
            sa.String(36),
            sa.ForeignKey("eairi_submissions.submission_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("row_number", sa.Integer(), primary_key=True),
        sa.Column(
            "message_id",
            sa.Integer(),
            sa.ForeignKey("eairi_messages.id", ondelete="RESTRICT"),
        ),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column(
            "errors",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint("row_number > 0", name="ck_eairi_submission_item_row"),
        sa.CheckConstraint(
            "status IN ('VALID', 'INVALID')",
            name="ck_eairi_submission_item_status",
        ),
    )
    op.create_index(
        "ix_eairi_submission_items_message",
        "eairi_submission_items",
        ["message_id"],
        postgresql_where=sa.text("message_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_eairi_submission_items_message", table_name="eairi_submission_items")
    op.drop_table("eairi_submission_items")
    op.drop_index("ix_eairi_submissions_status_created", table_name="eairi_submissions")
    op.drop_index("ix_eairi_submissions_client_created", table_name="eairi_submissions")
    op.drop_table("eairi_submissions")

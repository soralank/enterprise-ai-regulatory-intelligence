"""add durable investigation job persistence

Revision ID: d3c42f9a17b6
Revises: b1ea8cacda13
Create Date: 2026-12-27

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d3c42f9a17b6"
down_revision: Union[str, Sequence[str], None] = "b1ea8cacda13"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ACTIVE_JOB_PREDICATE = "status IN ('QUEUED', 'RUNNING', 'RETRY_WAIT')"
MAX_TOTAL_PROVIDER_CALLS = 3


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError(
            "Investigation job persistence requires PostgreSQL."
        )

    op.create_table(
        "eairi_investigation_jobs",
        sa.Column("job_id", sa.String(length=36), primary_key=True),
        sa.Column("message_error_id", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default=sa.text("'QUEUED'"),
            nullable=False,
        ),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("prompt_version", sa.String(length=100), nullable=False),
        sa.Column(
            "attempt_count",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column(
            "provider_calls_used",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "max_provider_calls",
            sa.Integer(),
            server_default=sa.text(str(MAX_TOTAL_PROVIDER_CALLS)),
            nullable=False,
        ),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("lease_owner", sa.String(length=128)),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True)),
        sa.Column(
            "fencing_token",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("result_investigation_id", sa.String(length=36)),
        sa.Column("last_error_code", sa.String(length=100)),
        sa.Column("last_error_message", sa.Text()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('QUEUED', 'RUNNING', 'RETRY_WAIT', 'COMPLETED', 'FAILED')",
            name="ck_eairi_inv_job_status",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0 AND max_attempts > 0 "
            "AND attempt_count <= max_attempts",
            name="ck_eairi_inv_job_attempts",
        ),
        sa.CheckConstraint(
            "provider_calls_used >= 0 AND max_provider_calls > 0 "
            "AND provider_calls_used <= max_provider_calls",
            name="ck_eairi_inv_job_provider_calls",
        ),
        sa.CheckConstraint(
            f"max_provider_calls = {MAX_TOTAL_PROVIDER_CALLS}",
            name="ck_eairi_inv_job_total_provider_call_budget",
        ),
        sa.CheckConstraint(
            "fencing_token >= 0",
            name="ck_eairi_inv_job_fencing_token",
        ),
        sa.CheckConstraint(
            "length(request_fingerprint) = 64",
            name="ck_eairi_inv_job_fingerprint_length",
        ),
        sa.CheckConstraint(
            """
            (
                status = 'QUEUED'
                AND attempt_count = 0
                AND provider_calls_used = 0
                AND lease_owner IS NULL
                AND lease_expires_at IS NULL
                AND heartbeat_at IS NULL
                AND finished_at IS NULL
                AND result_investigation_id IS NULL
            )
            OR
            (
                status = 'RETRY_WAIT'
                AND attempt_count > 0
                AND attempt_count < max_attempts
                AND provider_calls_used < max_provider_calls
                AND lease_owner IS NULL
                AND lease_expires_at IS NULL
                AND heartbeat_at IS NULL
                AND finished_at IS NULL
                AND result_investigation_id IS NULL
                AND last_error_code IS NOT NULL
            )
            OR
            (
                status = 'RUNNING'
                AND attempt_count > 0
                AND lease_owner IS NOT NULL
                AND lease_expires_at IS NOT NULL
                AND heartbeat_at IS NOT NULL
                AND finished_at IS NULL
                AND result_investigation_id IS NULL
            )
            OR
            (
                status = 'COMPLETED'
                AND lease_owner IS NULL
                AND lease_expires_at IS NULL
                AND heartbeat_at IS NULL
                AND finished_at IS NOT NULL
                AND result_investigation_id IS NOT NULL
            )
            OR
            (
                status = 'FAILED'
                AND lease_owner IS NULL
                AND lease_expires_at IS NULL
                AND heartbeat_at IS NULL
                AND finished_at IS NOT NULL
                AND result_investigation_id IS NULL
                AND last_error_code IS NOT NULL
            )
            """,
            name="ck_eairi_inv_job_state_shape",
        ),
        sa.ForeignKeyConstraint(
            ["message_error_id"],
            ["eairi_message_errors.id"],
            name="fk_eairi_inv_job_message_error",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["result_investigation_id"],
            ["eairi_investigations.investigation_id"],
            name="fk_eairi_inv_job_result",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "result_investigation_id",
            name="uq_eairi_inv_job_result",
        ),
    )
    op.create_index(
        "uq_eairi_inv_job_one_active_per_error",
        "eairi_investigation_jobs",
        ["message_error_id"],
        unique=True,
        postgresql_where=sa.text(ACTIVE_JOB_PREDICATE),
    )
    op.create_index(
        "ix_eairi_inv_job_claimable",
        "eairi_investigation_jobs",
        ["available_at", "created_at", "job_id"],
        postgresql_where=sa.text("status IN ('QUEUED', 'RETRY_WAIT')"),
    )
    op.create_index(
        "ix_eairi_inv_job_expired_lease",
        "eairi_investigation_jobs",
        ["lease_expires_at"],
        postgresql_where=sa.text("status = 'RUNNING'"),
    )
    op.create_index(
        "ix_eairi_inv_job_error_history",
        "eairi_investigation_jobs",
        ["message_error_id", "created_at", "job_id"],
    )
    op.create_table(
        "eairi_investigation_job_idempotency_keys",
        sa.Column("idempotency_scope", sa.String(length=128), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("job_id", sa.String(length=36), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(request_fingerprint) = 64",
            name="ck_eairi_inv_job_key_fingerprint_length",
        ),
        sa.CheckConstraint(
            "idempotency_scope = 'GLOBAL'",
            name="ck_eairi_inv_job_idempotency_scope",
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["eairi_investigation_jobs.job_id"],
            name="fk_eairi_inv_job_key_job",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "idempotency_scope",
            "idempotency_key",
            name="pk_eairi_inv_job_idempotency",
        ),
    )
    op.create_index(
        "ix_eairi_inv_job_idempotency_job",
        "eairi_investigation_job_idempotency_keys",
        ["job_id"],
    )

    op.execute(
        """
        CREATE FUNCTION eairi_guard_investigation_job_update()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Investigation job history cannot be deleted';
            END IF;

            IF OLD.status IN ('COMPLETED', 'FAILED') THEN
                RAISE EXCEPTION 'Terminal investigation jobs are immutable';
            END IF;

            IF NEW.job_id IS DISTINCT FROM OLD.job_id
               OR NEW.message_error_id IS DISTINCT FROM OLD.message_error_id
               OR NEW.request_fingerprint IS DISTINCT FROM OLD.request_fingerprint
               OR NEW.prompt_version IS DISTINCT FROM OLD.prompt_version
               OR NEW.max_attempts IS DISTINCT FROM OLD.max_attempts
               OR NEW.max_provider_calls IS DISTINCT FROM OLD.max_provider_calls
               OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
                RAISE EXCEPTION
                    'Investigation job identity and execution policy are immutable';
            END IF;

            IF NEW.status = OLD.status THEN
                IF OLD.status <> 'RUNNING' THEN
                    RAISE EXCEPTION
                        'Only running investigation jobs allow same-state updates';
                END IF;
                IF NEW.attempt_count <> OLD.attempt_count
                   OR NEW.fencing_token <> OLD.fencing_token
                   OR NEW.lease_owner IS DISTINCT FROM OLD.lease_owner
                   OR NEW.provider_calls_used < OLD.provider_calls_used
                   OR NEW.provider_calls_used > OLD.provider_calls_used + 1 THEN
                    RAISE EXCEPTION
                        'Invalid same-state investigation job counter update';
                END IF;
            ELSIF NOT (
                (OLD.status = 'QUEUED' AND NEW.status = 'RUNNING')
                OR (OLD.status = 'RETRY_WAIT' AND NEW.status = 'RUNNING')
                OR (
                    OLD.status = 'RUNNING'
                    AND NEW.status IN ('RETRY_WAIT', 'COMPLETED', 'FAILED')
                )
            ) THEN
                RAISE EXCEPTION
                    'Invalid investigation job transition: % -> %',
                    OLD.status,
                    NEW.status;
            ELSIF NEW.status = 'RUNNING' THEN
                IF NEW.attempt_count <> OLD.attempt_count + 1
                   OR NEW.fencing_token <> OLD.fencing_token + 1 THEN
                    RAISE EXCEPTION
                        'Claim must increment attempt count and fencing token';
                END IF;
            ELSIF NEW.attempt_count <> OLD.attempt_count
                  OR NEW.fencing_token <> OLD.fencing_token
                  OR NEW.provider_calls_used <> OLD.provider_calls_used THEN
                RAISE EXCEPTION
                    'Non-claim transitions cannot change job counters';
            END IF;

            RETURN NEW;
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_eairi_inv_job_update
        BEFORE UPDATE OR DELETE ON eairi_investigation_jobs
        FOR EACH ROW
        EXECUTE FUNCTION eairi_guard_investigation_job_update()
        """
    )
    op.execute(
        """
        CREATE FUNCTION eairi_validate_investigation_job_key()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            expected_fingerprint VARCHAR(64);
        BEGIN
            SELECT request_fingerprint
            INTO expected_fingerprint
            FROM eairi_investigation_jobs
            WHERE job_id = NEW.job_id;

            IF expected_fingerprint IS NULL
               OR expected_fingerprint <> NEW.request_fingerprint THEN
                RAISE EXCEPTION
                    'Idempotency key fingerprint does not match its job';
            END IF;

            RETURN NEW;
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_eairi_inv_job_key_fingerprint
        BEFORE INSERT ON eairi_investigation_job_idempotency_keys
        FOR EACH ROW
        EXECUTE FUNCTION eairi_validate_investigation_job_key()
        """
    )
    op.execute(
        """
        CREATE FUNCTION eairi_guard_investigation_job_key_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION
                'Investigation idempotency-key history is immutable';
            RETURN OLD;
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_eairi_inv_job_key_immutable
        BEFORE UPDATE OR DELETE ON eairi_investigation_job_idempotency_keys
        FOR EACH ROW
        EXECUTE FUNCTION eairi_guard_investigation_job_key_mutation()
        """
    )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        raise RuntimeError(
            "Investigation job persistence requires PostgreSQL."
        )
    has_history = op.get_bind().execute(
        sa.text(
            """
            SELECT EXISTS (
                SELECT 1 FROM eairi_investigation_jobs
            ) OR EXISTS (
                SELECT 1 FROM eairi_investigation_job_idempotency_keys
            )
            """
        )
    ).scalar_one()
    if has_history:
        raise RuntimeError(
            "Cannot downgrade investigation job persistence while job or "
            "idempotency history exists."
        )

    op.execute(
        "DROP TRIGGER trg_eairi_inv_job_key_immutable "
        "ON eairi_investigation_job_idempotency_keys"
    )
    op.execute(
        "DROP FUNCTION eairi_guard_investigation_job_key_mutation()"
    )
    op.execute(
        "DROP TRIGGER trg_eairi_inv_job_key_fingerprint "
        "ON eairi_investigation_job_idempotency_keys"
    )
    op.execute("DROP FUNCTION eairi_validate_investigation_job_key()")
    op.execute(
        "DROP TRIGGER trg_eairi_inv_job_update ON eairi_investigation_jobs"
    )
    op.execute("DROP FUNCTION eairi_guard_investigation_job_update()")
    op.drop_index(
        "ix_eairi_inv_job_idempotency_job",
        table_name="eairi_investigation_job_idempotency_keys",
    )
    op.drop_table("eairi_investigation_job_idempotency_keys")
    op.drop_table("eairi_investigation_jobs")

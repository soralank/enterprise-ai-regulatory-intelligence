"""add client authentication and tenant ownership

Revision ID: 31a7c4e8d2f1
Revises: 8fc14a74b203
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "31a7c4e8d2f1"
down_revision: Union[str, Sequence[str], None] = "8fc14a74b203"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # IF NOT EXISTS adopts the matching auth tables already used by existing
    # deployments while also making a fresh Alembic database self contained.
    op.execute("""
        CREATE TABLE IF NOT EXISTS eairi_clients (
            client_id VARCHAR(36) PRIMARY KEY,
            display_name TEXT NOT NULL,
            status VARCHAR(12) NOT NULL DEFAULT 'ACTIVE'
                CHECK (status IN ('ACTIVE', 'DISABLED')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS eairi_auth_users (
            user_id VARCHAR(36) PRIMARY KEY,
            issuer TEXT NOT NULL,
            subject TEXT NOT NULL,
            status VARCHAR(12) NOT NULL DEFAULT 'ACTIVE'
                CHECK (status IN ('ACTIVE', 'DISABLED')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT uq_eairi_auth_user_identity UNIQUE (issuer, subject)
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS eairi_client_memberships (
            client_id VARCHAR(36) NOT NULL REFERENCES eairi_clients(client_id),
            user_id VARCHAR(36) NOT NULL REFERENCES eairi_auth_users(user_id),
            role VARCHAR(16) NOT NULL
                CHECK (role IN ('ADMIN', 'CLIENT_ADMIN', 'CLIENT_USER')),
            status VARCHAR(12) NOT NULL DEFAULT 'ACTIVE'
                CHECK (status IN ('ACTIVE', 'DISABLED')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (client_id, user_id)
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS eairi_client_credentials (
            credential_id VARCHAR(36) PRIMARY KEY,
            client_id VARCHAR(36) NOT NULL REFERENCES eairi_clients(client_id),
            auth_method VARCHAR(16) NOT NULL,
            credential_ref TEXT NOT NULL,
            secret_verifier BYTEA,
            status VARCHAR(12) NOT NULL DEFAULT 'ACTIVE'
                CHECK (status IN ('ACTIVE', 'DISABLED')),
            expires_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT uq_eairi_client_credential_ref
                UNIQUE (client_id, auth_method, credential_ref)
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS eairi_auth_sessions (
            session_id VARCHAR(36) PRIMARY KEY,
            client_id VARCHAR(36) NOT NULL REFERENCES eairi_clients(client_id),
            user_id VARCHAR(36) REFERENCES eairi_auth_users(user_id),
            credential_id VARCHAR(36) REFERENCES eairi_client_credentials(credential_id),
            auth_method VARCHAR(16) NOT NULL,
            session_token_hash BYTEA,
            issued_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            expires_at TIMESTAMPTZ NOT NULL,
            revoked_at TIMESTAMPTZ
        )
    """)
    # Earlier deployments used these tables for API credentials. Extend the
    # allowlists without changing or invalidating existing memberships.
    op.execute("ALTER TABLE eairi_client_memberships DROP CONSTRAINT IF EXISTS eairi_client_memberships_role_check")
    op.execute("""
        ALTER TABLE eairi_client_memberships
        ADD CONSTRAINT eairi_client_memberships_role_check
        CHECK (role IN ('PLATFORM_ADMIN', 'ADMIN', 'CLIENT_ADMIN', 'CLIENT_USER', 'OWNER', 'SUBMITTER', 'VIEWER'))
    """)
    op.execute("ALTER TABLE eairi_client_credentials DROP CONSTRAINT IF EXISTS eairi_client_credentials_auth_method_check")
    op.execute("""
        ALTER TABLE eairi_client_credentials
        ADD CONSTRAINT eairi_client_credentials_auth_method_check
        CHECK (auth_method IN ('PASSWORD', 'CLIENT_SECRET', 'MTLS', 'SFTP_SSH'))
    """)
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS uq_eairi_auth_user_email
        ON eairi_auth_users (lower(subject)) WHERE issuer = 'local'
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_eairi_auth_session_expiry
        ON eairi_auth_sessions (expires_at) WHERE revoked_at IS NULL
    """)
    op.execute("ALTER TABLE eairi_messages ADD COLUMN IF NOT EXISTS client_id VARCHAR(36)")
    op.execute("""
        DO $$ BEGIN
            ALTER TABLE eairi_messages
                ADD CONSTRAINT fk_eairi_messages_client
                FOREIGN KEY (client_id) REFERENCES eairi_clients(client_id);
        EXCEPTION WHEN duplicate_object THEN NULL;
        END $$
    """)
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_eairi_messages_client_received
        ON eairi_messages (client_id, received_ts DESC)
    """)


def downgrade() -> None:
    raise RuntimeError(
        "Client authentication migration cannot be downgraded safely because "
        "it may have adopted existing identity records and tenant ownership."
    )

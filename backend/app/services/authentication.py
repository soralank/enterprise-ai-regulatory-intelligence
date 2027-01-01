from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from backend.app.core.config import settings

SESSION_COOKIE_NAME = "eairi_session"
SESSION_LIFETIME = timedelta(hours=12)
PASSWORD_HASHER = PasswordHasher()


@dataclass(frozen=True)
class AuthenticatedUser:
    user_id: str
    email: str
    role: str
    client_id: str
    client_name: str


class AuthenticationService:
    def __init__(self, database_url: str | None = None) -> None:
        url = make_url(database_url or settings.database_url)
        if url.drivername in {"postgres", "postgresql"}:
            url = url.set(drivername="postgresql+psycopg")
        self._engine = create_engine(url, pool_pre_ping=True)

    @staticmethod
    def _token_digest(token: str) -> bytes:
        return hashlib.sha256(token.encode("ascii")).digest()

    def login(self, email: str, password: str) -> tuple[str, AuthenticatedUser] | None:
        normalized_email = email.strip().casefold()
        if "@" not in normalized_email:
            return None
        with self._engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT u.user_id, u.subject AS email, m.role, m.client_id,
                           c.display_name, cred.credential_id,
                           cred.secret_verifier
                    FROM eairi_auth_users AS u
                    JOIN eairi_client_memberships AS m ON m.user_id = u.user_id
                    JOIN eairi_clients AS c ON c.client_id = m.client_id
                    JOIN eairi_client_credentials AS cred
                      ON cred.client_id = m.client_id
                     AND cred.credential_ref = u.user_id
                     AND cred.auth_method = 'PASSWORD'
                    WHERE lower(u.subject) = :email
                      AND u.issuer = 'local'
                      AND u.status = 'ACTIVE'
                      AND m.status = 'ACTIVE'
                      AND c.status = 'ACTIVE'
                      AND cred.status = 'ACTIVE'
                      AND (cred.expires_at IS NULL OR cred.expires_at > :now)
                    """
                ),
                {"email": normalized_email, "now": datetime.now(timezone.utc)},
            ).mappings().all()

        valid_rows = []
        for row in rows:
            try:
                encoded = bytes(row["secret_verifier"]).decode("utf-8")
                if PASSWORD_HASHER.verify(encoded, password):
                    valid_rows.append(row)
            except (InvalidHashError, VerificationError, VerifyMismatchError, TypeError):
                continue

        if len(valid_rows) != 1:
            # Avoid selecting an implicit tenant when an identity belongs to
            # multiple clients. Client selection can be added to login later.
            return None

        row = valid_rows[0]
        raw_token = secrets.token_urlsafe(32)
        issued_at = datetime.now(timezone.utc)
        with self._engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO eairi_auth_sessions
                        (session_id, client_id, user_id, credential_id,
                         auth_method, session_token_hash, issued_at, expires_at)
                    VALUES
                        (:session_id, :client_id, NULL, :credential_id,
                         'PASSWORD', :token_hash, :issued_at, :expires_at)
                    """
                ),
                {
                    "session_id": str(uuid4()),
                    "client_id": row["client_id"],
                    "credential_id": row["credential_id"],
                    "token_hash": self._token_digest(raw_token),
                    "issued_at": issued_at,
                    "expires_at": issued_at + SESSION_LIFETIME,
                },
            )
        stored_role = row["role"]
        role = {
            "ADMIN": "CLIENT_ADMIN",
            "OWNER": "CLIENT_ADMIN",
            "SUBMITTER": "CLIENT_USER",
            "VIEWER": "CLIENT_USER",
        }.get(stored_role, stored_role)
        return raw_token, AuthenticatedUser(
            user_id=row["user_id"],
            email=row["email"],
            role=role,
            client_id=row["client_id"],
            client_name=row["display_name"],
        )

    def authenticate(self, raw_token: str | None) -> AuthenticatedUser | None:
        if not raw_token or len(raw_token) > 128:
            return None
        with self._engine.connect() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT u.user_id, u.subject AS email, m.role, s.client_id,
                           c.display_name
                    FROM eairi_auth_sessions AS s
                    JOIN eairi_client_credentials AS cred
                      ON cred.credential_id = s.credential_id
                     AND cred.client_id = s.client_id
                    JOIN eairi_auth_users AS u
                      ON u.user_id = cred.credential_ref
                     AND u.issuer = 'local'
                    JOIN eairi_client_memberships AS m
                      ON m.user_id = u.user_id AND m.client_id = s.client_id
                    JOIN eairi_clients AS c ON c.client_id = s.client_id
                    WHERE s.session_token_hash = :token_hash
                      AND s.revoked_at IS NULL
                      AND s.expires_at > :now
                      AND s.auth_method = 'PASSWORD'
                      AND cred.auth_method = 'PASSWORD'
                      AND cred.status = 'ACTIVE'
                      AND (cred.expires_at IS NULL OR cred.expires_at > :now)
                      AND u.status = 'ACTIVE'
                      AND m.status = 'ACTIVE'
                      AND c.status = 'ACTIVE'
                    """
                ),
                {
                    "token_hash": self._token_digest(raw_token),
                    "now": datetime.now(timezone.utc),
                },
            ).mappings().one_or_none()
        if row is None:
            return None
        stored_role = row["role"]
        role = {
            "ADMIN": "CLIENT_ADMIN",
            "OWNER": "CLIENT_ADMIN",
            "SUBMITTER": "CLIENT_USER",
            "VIEWER": "CLIENT_USER",
        }.get(stored_role, stored_role)
        return AuthenticatedUser(
            user_id=row["user_id"],
            email=row["email"],
            role=role,
            client_id=row["client_id"],
            client_name=row["display_name"],
        )

    def logout(self, raw_token: str | None) -> None:
        if not raw_token or len(raw_token) > 128:
            return
        with self._engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE eairi_auth_sessions
                    SET revoked_at = :now
                    WHERE session_token_hash = :token_hash
                      AND revoked_at IS NULL
                    """
                ),
                {
                    "token_hash": self._token_digest(raw_token),
                    "now": datetime.now(timezone.utc),
                },
            )

    def provision_user(
        self,
        *,
        email: str,
        password: str,
        role: str,
        client_name: str,
        client_id: str | None = None,
    ) -> str:
        """Backend-only account provisioning; deliberately has no API route."""
        normalized_email = email.strip().casefold()
        if "@" not in normalized_email:
            raise ValueError("email must be a valid email address")
        if role not in {"ADMIN", "CLIENT_ADMIN", "CLIENT_USER"}:
            raise ValueError("role must be ADMIN, CLIENT_ADMIN, or CLIENT_USER")
        if len(password) < 12:
            raise ValueError("password must be at least 12 characters")
        user_id = str(uuid4())
        create_client = client_id is None
        client_id = client_id or str(uuid4())
        stored_role = "PLATFORM_ADMIN" if role == "ADMIN" else role
        verifier = PASSWORD_HASHER.hash(password).encode("utf-8")
        with self._engine.begin() as connection:
            if connection.execute(
                text("SELECT 1 FROM eairi_auth_users WHERE issuer = 'local' AND lower(subject) = :email"),
                {"email": normalized_email},
            ).first():
                raise ValueError("An account with that email already exists")
            if create_client:
                connection.execute(
                    text("INSERT INTO eairi_clients (client_id, display_name, status, created_at) VALUES (:client_id, :name, 'ACTIVE', :now)"),
                    {"client_id": client_id, "name": client_name, "now": datetime.now(timezone.utc)},
                )
            elif connection.execute(
                text("SELECT 1 FROM eairi_clients WHERE client_id = :client_id AND status = 'ACTIVE'"),
                {"client_id": client_id},
            ).first() is None:
                raise ValueError("client_id does not identify an active client")
            connection.execute(
                text("INSERT INTO eairi_auth_users (user_id, issuer, subject, status, created_at) VALUES (:user_id, 'local', :email, 'ACTIVE', :now)"),
                {"user_id": user_id, "email": normalized_email, "now": datetime.now(timezone.utc)},
            )
            connection.execute(
                text("INSERT INTO eairi_client_memberships (client_id, user_id, role, status, created_at) VALUES (:client_id, :user_id, :role, 'ACTIVE', :now)"),
                {"client_id": client_id, "user_id": user_id, "role": stored_role, "now": datetime.now(timezone.utc)},
            )
            connection.execute(
                text("INSERT INTO eairi_client_credentials (credential_id, client_id, auth_method, credential_ref, secret_verifier, status, created_at) VALUES (:credential_id, :client_id, 'PASSWORD', :user_id, :verifier, 'ACTIVE', :now)"),
                {"credential_id": str(uuid4()), "client_id": client_id, "user_id": user_id, "verifier": verifier, "now": datetime.now(timezone.utc)},
            )
        return user_id

    def close(self) -> None:
        self._engine.dispose()


def get_password_hasher() -> PasswordHasher:
    return PASSWORD_HASHER

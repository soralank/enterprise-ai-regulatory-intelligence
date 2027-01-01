from sqlalchemy import text
from fastapi.testclient import TestClient

from backend.app.core.config import settings
from backend.app.main import app
from backend.app.services.auth_dependencies import (
    get_authentication_service,
    get_current_user,
)
from backend.app.services.authentication import AuthenticationService


def _auth_service(tmp_path) -> AuthenticationService:
    service = AuthenticationService(
        f"sqlite:///{tmp_path / 'authentication.sqlite3'}"
    )
    statements = (
        """
        CREATE TABLE eairi_clients (
            client_id TEXT PRIMARY KEY,
            display_name TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at DATETIME NOT NULL
        )
        """,
        """
        CREATE TABLE eairi_auth_users (
            user_id TEXT PRIMARY KEY,
            issuer TEXT NOT NULL,
            subject TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at DATETIME NOT NULL,
            UNIQUE (issuer, subject)
        )
        """,
        """
        CREATE TABLE eairi_client_memberships (
            client_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            role TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at DATETIME NOT NULL,
            PRIMARY KEY (client_id, user_id)
        )
        """,
        """
        CREATE TABLE eairi_client_credentials (
            credential_id TEXT PRIMARY KEY,
            client_id TEXT NOT NULL,
            auth_method TEXT NOT NULL,
            credential_ref TEXT NOT NULL,
            secret_verifier BLOB,
            status TEXT NOT NULL,
            expires_at DATETIME,
            created_at DATETIME NOT NULL,
            UNIQUE (client_id, credential_ref)
        )
        """,
        """
        CREATE TABLE eairi_auth_sessions (
            session_id TEXT PRIMARY KEY,
            client_id TEXT NOT NULL,
            user_id TEXT,
            credential_id TEXT,
            auth_method TEXT NOT NULL,
            session_token_hash BLOB UNIQUE,
            issued_at DATETIME NOT NULL,
            expires_at DATETIME NOT NULL,
            revoked_at DATETIME
        )
        """,
    )
    with service._engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))
    return service


def test_argon2id_password_and_server_side_session_lifecycle(tmp_path):
    service = _auth_service(tmp_path)
    try:
        user_id = service.provision_user(
            email="client@example.test",
            password="correct horse battery staple",
            role="CLIENT_ADMIN",
            client_name="Client A",
        )
        with service._engine.connect() as connection:
            verifier = connection.execute(
                text(
                    "SELECT secret_verifier FROM eairi_client_credentials "
                    "WHERE credential_ref = :user_id"
                ),
                {"user_id": user_id},
            ).scalar_one()
        assert bytes(verifier).decode().startswith("$argon2id$")

        assert service.login("client@example.test", "wrong password") is None
        authenticated = service.login(
            "CLIENT@example.test", "correct horse battery staple"
        )
        assert authenticated is not None
        raw_token, user = authenticated
        assert user.role == "CLIENT_ADMIN"
        assert service.authenticate(raw_token) == user

        with service._engine.connect() as connection:
            stored_token = connection.execute(
                text("SELECT session_token_hash FROM eairi_auth_sessions")
            ).scalar_one()
            session_identity = connection.execute(
                text("SELECT user_id, credential_id FROM eairi_auth_sessions")
            ).one()
        assert bytes(stored_token) != raw_token.encode()
        assert session_identity.user_id is None
        assert session_identity.credential_id is not None

        service.logout(raw_token)
        assert service.authenticate(raw_token) is None
    finally:
        service.close()


def test_login_cookie_is_http_only_secure_in_production_and_logout_revokes(
    monkeypatch,
    tmp_path,
):
    service = _auth_service(tmp_path)
    service.provision_user(
        email="client@example.test",
        password="correct horse battery staple",
        role="CLIENT_USER",
        client_name="Client A",
    )
    monkeypatch.setattr(settings, "environment", "production")
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides[get_authentication_service] = lambda: service

    try:
        client = TestClient(app, base_url="https://testserver")
        response = client.post(
            "/api/v1/auth/login",
            json={
                "email": "client@example.test",
                "password": "correct horse battery staple",
            },
        )
        assert response.status_code == 200
        cookie = response.headers["set-cookie"].lower()
        assert "httponly" in cookie
        assert "secure" in cookie
        assert "samesite=lax" in cookie

        session = client.get("/api/v1/auth/session")
        assert session.status_code == 200
        assert session.json()["role"] == "CLIENT_USER"

        logged_out = client.post("/api/v1/auth/logout")
        assert logged_out.status_code == 204
        assert client.get("/api/v1/auth/session").status_code == 401
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_authentication_service, None)
        service.close()

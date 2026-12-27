import pytest

from backend.app.main import app
from backend.app.services.auth_dependencies import get_current_user
from backend.app.services.authentication import AuthenticatedUser


@pytest.fixture(autouse=True)
def backend_test_admin_session():
    """Provide a test-only platform identity to existing authenticated APIs."""
    test_admin = AuthenticatedUser(
        user_id="test-platform-admin",
        email="platform-admin@example.test",
        role="PLATFORM_ADMIN",
        client_id="test-platform",
        client_name="Test Platform",
    )
    app.dependency_overrides[get_current_user] = lambda: test_admin
    yield
    app.dependency_overrides.pop(get_current_user, None)

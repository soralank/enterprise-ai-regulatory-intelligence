from functools import lru_cache

from fastapi import Depends, HTTPException, Request, status

from backend.app.core.config import settings
from backend.app.services.authentication import (
    SESSION_COOKIE_NAME,
    AuthenticatedUser,
    AuthenticationService,
)


@lru_cache(maxsize=1)
def get_authentication_service() -> AuthenticationService:
    return AuthenticationService(settings.database_url)


def get_current_user(
    request: Request,
    auth: AuthenticationService = Depends(get_authentication_service),
) -> AuthenticatedUser:
    user = auth.authenticate(
        request.cookies.get(SESSION_COOKIE_NAME)
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication is required.",
            headers={"WWW-Authenticate": "Session"},
        )
    return user


def require_roles(*roles: str):
    def dependency(
        user: AuthenticatedUser = Depends(get_current_user),
    ) -> AuthenticatedUser:
        if user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your account does not have access to this operation.",
            )
        return user

    return dependency


def close_authentication_dependencies() -> None:
    if get_authentication_service.cache_info().currsize:
        get_authentication_service().close()
    get_authentication_service.cache_clear()


from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError

from backend.app.api.routes import router
from backend.app.core.config import settings
from backend.app.services.investigation_dependencies import (
    get_investigation_repository,
)
from backend.app.services.investigation_repository import InvestigationRepository

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "Enterprise AI platform for synthetic regulatory "
        "exception investigation and resolution."
    ),
)

app.include_router(router)


@app.exception_handler(RequestValidationError)
async def record_schema_invalid_transaction(
    request: Request,
    error: RequestValidationError,
):
    if request.url.path in {
        "/api/v1/transactions/preview",
        "/api/v1/transactions/validate",
    }:
        repository_provider = request.app.dependency_overrides.get(
            get_investigation_repository,
            get_investigation_repository,
        )
        repository: InvestigationRepository = repository_provider()
        repository.save_schema_invalid_request(
            await request.body(),
            error.errors(),
            request.url.path,
        )

    return await request_validation_exception_handler(request, error)


@app.get("/health", tags=["Health"])
def health_check():
    return {
        "status": "healthy",
        "application": settings.app_name,
        "version": settings.app_version,
        "environment": settings.environment,
    }

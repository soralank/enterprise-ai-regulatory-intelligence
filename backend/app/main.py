
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import SQLAlchemyError

from backend.app.api.routes import router
from backend.app.core.config import settings
from backend.app.services.dashboard_dependencies import (
    close_dashboard_dependencies,
)
from backend.app.services.investigation_dependencies import (
    close_investigation_dependencies,
    get_investigation_repository,
)
from backend.app.services.investigation_repository import InvestigationRepository
from backend.app.services.knowledge_dependencies import (
    close_knowledge_dependencies,
)
from backend.app.services.schema_error_persistence import (
    SchemaErrorPersistenceService,
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
    yield
    close_dashboard_dependencies()
    close_knowledge_dependencies()
    close_investigation_dependencies()


def configure_cors(application: FastAPI, allowed_origins: list[str]) -> None:
    if allowed_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=allowed_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "Enterprise AI platform for synthetic regulatory "
        "exception investigation and resolution."
    ),
    lifespan=lifespan,
)

configure_cors(app, settings.cors_allowed_origins)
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
        try:
            repository_provider = request.app.dependency_overrides.get(
                get_investigation_repository,
                get_investigation_repository,
            )
            repository: InvestigationRepository = repository_provider()
            SchemaErrorPersistenceService(repository).persist(
                await request.body(),
                error.errors(),
                request.url.path,
            )
        except SQLAlchemyError:
            logger.exception(
                "Failed to persist schema-invalid transaction request",
                extra={"request_path": request.url.path},
            )
            response = await request_validation_exception_handler(
                request, error
            )
            response.headers["X-Validation-Error-Persistence"] = "failed"
            return response

        response = await request_validation_exception_handler(request, error)
        response.headers["X-Validation-Error-Persistence"] = "persisted"
        return response

    return await request_validation_exception_handler(request, error)


@app.get("/health", tags=["Health"])
def health_check():
    return {
        "status": "healthy",
        "application": settings.app_name,
        "version": settings.app_version,
        "environment": settings.environment,
    }

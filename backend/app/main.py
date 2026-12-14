
from fastapi import FastAPI

from backend.app.api.routes import router
from backend.app.core.config import settings

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "Enterprise AI platform for synthetic regulatory "
        "exception investigation and resolution."
    ),
)

app.include_router(router)


@app.get("/health", tags=["Health"])
def health_check():
    return {
        "status": "healthy",
        "application": settings.app_name,
        "version": settings.app_version,
        "environment": settings.environment,
    }

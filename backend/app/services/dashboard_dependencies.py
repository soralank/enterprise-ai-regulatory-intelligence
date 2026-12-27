from functools import lru_cache

from backend.app.core.config import settings
from backend.app.services.dashboard_repository import DashboardRepository
from backend.app.services.dashboard_service import DashboardService
from backend.app.services.investigation_dependencies import (
    get_investigation_repository,
)


@lru_cache(maxsize=1)
def get_dashboard_service() -> DashboardService:
    # Ensure the existing transaction tables and current view are initialized.
    get_investigation_repository()
    return DashboardService(DashboardRepository(settings.database_url))


def close_dashboard_dependencies() -> None:
    if get_dashboard_service.cache_info().currsize:
        get_dashboard_service().close()
    get_dashboard_service.cache_clear()

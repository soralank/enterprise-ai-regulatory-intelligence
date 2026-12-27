from functools import lru_cache

from backend.app.core.config import settings
from backend.app.services.investigation_dependencies import (
    get_investigation_repository,
)
from backend.app.services.submission_processing import SubmissionProcessingService
from backend.app.services.submission_repository import SubmissionRepository
from backend.app.services.submission_storage import SubmissionFileStore


@lru_cache(maxsize=1)
def get_submission_repository() -> SubmissionRepository:
    return SubmissionRepository(settings.database_url)


@lru_cache(maxsize=1)
def get_submission_file_store() -> SubmissionFileStore:
    return SubmissionFileStore(settings.submission_storage_dir)


@lru_cache(maxsize=1)
def get_submission_processing_service() -> SubmissionProcessingService:
    return SubmissionProcessingService(
        submissions=get_submission_repository(),
        transactions=get_investigation_repository(),
        file_store=get_submission_file_store(),
    )


def close_submission_dependencies() -> None:
    get_submission_processing_service.cache_clear()
    if get_submission_repository.cache_info().currsize:
        get_submission_repository().close()
    get_submission_repository.cache_clear()
    get_submission_file_store.cache_clear()

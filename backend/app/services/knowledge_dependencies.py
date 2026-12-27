from functools import lru_cache

from backend.app.core.config import settings
from backend.app.services.knowledge_base_service import KnowledgeBaseService
from backend.app.services.knowledge_repository import KnowledgeRepository


@lru_cache(maxsize=1)
def get_knowledge_base_service() -> KnowledgeBaseService:
    return KnowledgeBaseService(KnowledgeRepository(settings.database_url))


def close_knowledge_dependencies() -> None:
    if get_knowledge_base_service.cache_info().currsize:
        get_knowledge_base_service().close()
    get_knowledge_base_service.cache_clear()

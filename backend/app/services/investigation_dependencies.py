from functools import lru_cache

from fastapi import Depends

from backend.agents.investigation_agent import InvestigationAgent
from backend.app.core.config import settings
from backend.app.services.exception_list_service import ExceptionListService
from backend.app.services.investigation_repository import InvestigationRepository
from backend.app.services.llm_provider import ClaudeInvestigationProvider
from backend.app.services.transaction_validation_service import (
    TransactionValidationService,
)
from backend.tools.evidence_retrieval import EvidenceRetriever


@lru_cache(maxsize=1)
def get_investigation_repository() -> InvestigationRepository:
    return InvestigationRepository(settings.database_url)


@lru_cache(maxsize=1)
def _build_investigation_agent(
    repository: InvestigationRepository,
) -> InvestigationAgent:
    api_key = (
        settings.anthropic_api_key.get_secret_value()
        if settings.anthropic_api_key is not None
        else None
    )
    return InvestigationAgent(
        repository=repository,
        evidence_retriever=EvidenceRetriever(),
        llm_provider=ClaudeInvestigationProvider(
            api_key=api_key,
            model=settings.anthropic_model,
        ),
    )


def get_investigation_agent(
    repository: InvestigationRepository = Depends(get_investigation_repository),
) -> InvestigationAgent:
    return _build_investigation_agent(repository)


def get_transaction_validation_service(
    repository: InvestigationRepository = Depends(get_investigation_repository),
) -> TransactionValidationService:
    return TransactionValidationService(repository)


def get_exception_list_service(
    repository: InvestigationRepository = Depends(get_investigation_repository),
) -> ExceptionListService:
    return ExceptionListService(repository)


def close_investigation_dependencies() -> None:
    _build_investigation_agent.cache_clear()
    if get_investigation_repository.cache_info().currsize:
        get_investigation_repository().close()
    get_investigation_repository.cache_clear()

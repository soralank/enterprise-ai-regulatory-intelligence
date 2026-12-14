from functools import lru_cache

from backend.agents.investigation_agent import InvestigationAgent
from backend.app.core.config import settings
from backend.app.services.investigation_repository import InvestigationRepository
from backend.app.services.llm_provider import ClaudeInvestigationProvider
from backend.tools.evidence_retrieval import EvidenceRetriever


@lru_cache(maxsize=1)
def get_investigation_repository() -> InvestigationRepository:
    return InvestigationRepository(settings.database_url)


@lru_cache(maxsize=1)
def get_investigation_agent() -> InvestigationAgent:
    api_key = (
        settings.anthropic_api_key.get_secret_value()
        if settings.anthropic_api_key is not None
        else None
    )
    return InvestigationAgent(
        repository=get_investigation_repository(),
        evidence_retriever=EvidenceRetriever(),
        llm_provider=ClaudeInvestigationProvider(
            api_key=api_key,
            model=settings.anthropic_model,
        ),
    )

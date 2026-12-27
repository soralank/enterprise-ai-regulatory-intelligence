from uuid import uuid4

from backend.app.schemas.investigation import InvestigationResult
from backend.app.services.investigation_repository import (
    InvestigationJobRecord,
    InvestigationRepository,
)
from backend.app.services.llm_provider import LLMProvider
from backend.tools.evidence_retrieval import EvidenceRetriever
from backend.workflows.investigation_graph import build_investigation_graph


class InvestigationAgent:
    def __init__(
        self,
        repository: InvestigationRepository,
        evidence_retriever: EvidenceRetriever,
        llm_provider: LLMProvider,
        retry_delay_seconds: float = 0.25,
    ) -> None:
        self._graph = build_investigation_graph(
            repository=repository,
            evidence_retriever=evidence_retriever,
            llm_provider=llm_provider,
            retry_delay_seconds=retry_delay_seconds,
        )

    def investigate(
        self,
        exception_id: str,
        job: InvestigationJobRecord | None = None,
    ) -> InvestigationResult:
        state = self._graph.invoke(
            {
                "exception_id": exception_id,
                "investigation_id": str(uuid4()),
                "job": job,
                "exception_record": None,
                "evidence": None,
                "findings": None,
                "result": None,
            }
        )
        result = state.get("result")
        if result is None:
            raise RuntimeError("Investigation graph completed without a result.")
        return result

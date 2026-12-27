
from typing import Any

import pytest

from backend.tools.semantic_evidence_retrieval import (
    SemanticEvidenceRetriever,
)


class FakeEmbeddingService:
    def embed_text(self, text: str) -> list[float]:
        self.last_text = text
        return [0.1, 0.2, 0.3]


class FakeKnowledgeRepository:
    def __init__(self):
        self.received_arguments: dict[str, Any] | None = None
        self.closed = False

    def search_chunks(
        self,
        *,
        embedding: list[float],
        similarity_threshold: float,
        limit: int,
    ) -> list[dict[str, Any]]:
        self.received_arguments = {
            "embedding": embedding,
            "similarity_threshold": similarity_threshold,
            "limit": limit,
        }

        return [
            {
                "chunk_id": 1,
                "document_id": 1,
                "document_title": "UTI Reporting",
                "section_path": "Identifier consistency",
                "source_uri": "uti-reporting.md",
                "content": "Counterparties should use the same UTI.",
                "similarity": 0.65,
            }
        ]

    def close(self) -> None:
        self.closed = True


def test_semantic_retrieval_returns_evidence():
    repository = FakeKnowledgeRepository()

    retriever = SemanticEvidenceRetriever(
        repository=repository,
        embedding_service=FakeEmbeddingService(),
    )

    results = retriever.retrieve(
        "Why might counterparties report different UTIs?"
    )

    assert len(results) == 1
    assert results[0].document_title == "UTI Reporting"
    assert results[0].similarity == 0.65

    assert repository.received_arguments is not None
    assert repository.received_arguments["limit"] == 3
    assert repository.received_arguments["similarity_threshold"] == 0.45


def test_semantic_retrieval_rejects_empty_query():
    retriever = SemanticEvidenceRetriever(
        repository=FakeKnowledgeRepository(),
        embedding_service=FakeEmbeddingService(),
    )

    with pytest.raises(ValueError, match="cannot be empty"):
        retriever.retrieve("   ")


def test_semantic_retrieval_rejects_invalid_threshold():
    retriever = SemanticEvidenceRetriever(
        repository=FakeKnowledgeRepository(),
        embedding_service=FakeEmbeddingService(),
    )

    with pytest.raises(ValueError, match="between zero and one"):
        retriever.retrieve("UTI mismatch", similarity_threshold=1.5)


def test_semantic_retrieval_rejects_invalid_limit():
    retriever = SemanticEvidenceRetriever(
        repository=FakeKnowledgeRepository(),
        embedding_service=FakeEmbeddingService(),
    )

    with pytest.raises(ValueError, match="greater than zero"):
        retriever.retrieve("UTI mismatch", limit=0)

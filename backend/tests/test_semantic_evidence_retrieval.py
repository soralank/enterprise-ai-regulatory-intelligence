from typing import Any

import pytest

from backend.app.services.knowledge_repository import _SEARCH_CHUNKS_QUERY
from backend.tools.semantic_evidence_retrieval import (
    DEFAULT_SIMILARITY_THRESHOLD,
    SemanticEvidenceRetriever,
)


class FakeEmbeddingService:
    def __init__(self, vector: list[float] | None = None) -> None:
        self.vector = vector or [0.25, 0.5]
        self.queries: list[str] = []

    def embed_text(self, text: str) -> list[float]:
        self.queries.append(text)
        return self.vector


class FakeKnowledgeRepository:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self.rows = rows or []
        self.search_arguments: dict[str, Any] | None = None

    def search_chunks(
        self,
        *,
        embedding: list[float],
        similarity_threshold: float,
        limit: int,
    ) -> list[dict[str, Any]]:
        self.search_arguments = {
            "embedding": embedding,
            "similarity_threshold": similarity_threshold,
            "limit": limit,
        }
        return self.rows

    def close(self) -> None:
        pass


def test_retriever_embeds_query_and_returns_ranked_chunk_metadata():
    repository = FakeKnowledgeRepository(
        [
            {
                "chunk_id": 13,
                "document_id": 4,
                "document_title": "UTI Reporting",
                "section_path": "Identifier consistency",
                "source_uri": "data/knowledge/uti-reporting.md",
                "content": "Both counterparties should use the same UTI.",
                "similarity": 0.91,
            },
            {
                "chunk_id": 8,
                "document_id": 2,
                "document_title": "Data Quality",
                "section_path": "Counterparty validation",
                "source_uri": "data/knowledge/reporting-data-quality.md",
                "content": "Validate counterparty identifiers.",
                "similarity": 0.82,
            },
        ]
    )
    embedding_service = FakeEmbeddingService()
    retriever = SemanticEvidenceRetriever(repository, embedding_service)

    results = retriever.retrieve(
        "counterparty UTI consistency",
        limit=2,
        similarity_threshold=0.75,
    )

    assert embedding_service.queries == ["counterparty UTI consistency"]
    assert repository.search_arguments == {
        "embedding": [0.25, 0.5],
        "similarity_threshold": 0.75,
        "limit": 2,
    }
    assert [result.chunk_id for result in results] == [13, 8]
    assert results[0].document_title == "UTI Reporting"
    assert results[0].section_path == "Identifier consistency"
    assert results[0].source_uri == "data/knowledge/uti-reporting.md"
    assert results[0].similarity == 0.91


def test_retriever_returns_no_evidence_when_no_chunks_meet_threshold():
    repository = FakeKnowledgeRepository()
    retriever = SemanticEvidenceRetriever(repository, FakeEmbeddingService())

    results = retriever.retrieve(
        "unrelated query",
        similarity_threshold=DEFAULT_SIMILARITY_THRESHOLD,
    )

    assert results == []


@pytest.mark.parametrize(
    ("query", "limit", "threshold", "message"),
    [
        (" ", 3, 0.7, "query cannot be empty"),
        ("valid", 0, 0.7, "limit must be greater than zero"),
        ("valid", 3, -0.1, "threshold must be between zero and one"),
        ("valid", 3, 1.1, "threshold must be between zero and one"),
    ],
)
def test_retriever_rejects_invalid_input(query, limit, threshold, message):
    retriever = SemanticEvidenceRetriever(
        FakeKnowledgeRepository(),
        FakeEmbeddingService(),
    )

    with pytest.raises(ValueError, match=message):
        retriever.retrieve(
            query,
            limit=limit,
            similarity_threshold=threshold,
        )


def test_repository_search_filters_cosine_distance_before_limiting():
    normalized_statement = " ".join(str(_SEARCH_CHUNKS_QUERY).split())
    assert "<=>" in normalized_statement
    assert "<=> CAST(:embedding AS vector)" in normalized_statement
    assert "<= (1 - :similarity_threshold)" in normalized_statement
    assert "ORDER BY" in normalized_statement
    assert "LIMIT :limit" in normalized_statement

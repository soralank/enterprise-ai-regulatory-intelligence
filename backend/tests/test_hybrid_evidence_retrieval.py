
import pytest

from backend.tools.hybrid_evidence_retrieval import HybridEvidenceRetriever
from backend.tools.semantic_evidence_retrieval import SemanticEvidenceChunk


class FakeKeywordRetriever:
    def __init__(self, results: list[SemanticEvidenceChunk]) -> None:
        self.results = results
        self.last_query: str | None = None

    def retrieve(
        self,
        query: str,
        *,
        limit: int = 3,
    ) -> list[SemanticEvidenceChunk]:
        self.last_query = query
        return self.results[:limit]

    def close(self) -> None:
        pass


class FakeSemanticRetriever:
    def __init__(self, results: list[SemanticEvidenceChunk]) -> None:
        self.results = results
        self.closed = False
        self.last_query: str | None = None
        self.last_threshold: float | None = None

    def retrieve(
        self,
        query: str,
        *,
        limit: int = 3,
        similarity_threshold: float = 0.45,
    ) -> list[SemanticEvidenceChunk]:
        self.last_query = query
        self.last_threshold = similarity_threshold
        return self.results[:limit]

    def close(self) -> None:
        self.closed = True


def test_hybrid_retrieval_returns_ranked_evidence():
    keyword = [
        SemanticEvidenceChunk(
            chunk_id=10,
            document_id=1,
            document_title="UTI Reporting",
            section_path="Identifier consistency",
            source_uri="data/knowledge/uti-reporting.md",
            content="Both counterparties should use the same UTI.",
            similarity=0.5,
        )
    ]

    semantic = [
        SemanticEvidenceChunk(
            chunk_id=10,
            document_id=1,
            document_title="UTI Reporting",
            section_path="Identifier consistency",
            source_uri="data/knowledge/uti-reporting.md",
            content="Both counterparties should use the same UTI.",
            similarity=0.8,
        )
    ]

    retriever = HybridEvidenceRetriever(
        keyword_retriever=FakeKeywordRetriever(keyword),
        semantic_retriever=FakeSemanticRetriever(semantic),
    )

    results = retriever.retrieve(
        "Why might counterparties report different UTIs?"
    )

    assert len(results) == 1
    assert results[0].chunk_id == 10
    assert results[0].document_title == "UTI Reporting"
    assert results[0].section_path == "Identifier consistency"

    # Both retrievers ranked the same chunk first.
    # RRF should combine their contributions.
    expected_score = (1 / 61) + (1 / 61)

    assert results[0].rrf_score == pytest.approx(expected_score)


def test_hybrid_retrieval_rejects_invalid_limit():
    retriever = HybridEvidenceRetriever(
        keyword_retriever=FakeKeywordRetriever([]),
        semantic_retriever=FakeSemanticRetriever([]),
    )

    with pytest.raises(ValueError, match="greater than zero"):
        retriever.retrieve(
           "INVALID_UTI uti Invalid transaction identifier",
            limit=0,
        )


def test_hybrid_retrieval_rejects_invalid_rrf_k():
    with pytest.raises(ValueError, match="RRF k"):
        HybridEvidenceRetriever(
            keyword_retriever=FakeKeywordRetriever([]),
            semantic_retriever=FakeSemanticRetriever([]),
            rrf_k=0,
        )


def test_hybrid_retrieval_closes_semantic_retriever():
    semantic = FakeSemanticRetriever([])

    retriever = HybridEvidenceRetriever(
        keyword_retriever=FakeKeywordRetriever([]),
        semantic_retriever=semantic,
    )

    retriever.close()

    assert semantic.closed is True

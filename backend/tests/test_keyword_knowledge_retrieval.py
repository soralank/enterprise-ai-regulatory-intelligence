
from typing import Any

from backend.tools.keyword_knowledge_retrieval import (
    KeywordKnowledgeRetriever,
)


class FakeKnowledgeRepository:
    def __init__(self):
        self.closed = False

    def list_completed_chunks(self) -> list[dict[str, Any]]:
        return [
            {
                "chunk_id": 10,
                "document_id": 1,
                "document_title": "UTI Reporting",
                "section_path": "Identifier consistency",
                "source_uri": "data/knowledge/uti-reporting.md",
                "content": (
                    "Two counterparties may report different UTIs "
                    "when identifier generation is inconsistent."
                ),
            },
            {
                "chunk_id": 11,
                "document_id": 1,
                "document_title": "UTI Reporting",
                "section_path": "Reporting exceptions",
                "source_uri": "data/knowledge/uti-reporting.md",
                "content": (
                    "Reporting exceptions require investigation "
                    "and reconciliation."
                ),
            },
        ]

    def close(self) -> None:
        self.closed = True


def test_keyword_retrieval_returns_matching_chunks():
    repository = FakeKnowledgeRepository()
    retriever = KeywordKnowledgeRetriever(repository=repository)

    results = retriever.retrieve(
        "Why might counterparties report different UTIs?",
        limit=3,
    )

    assert results
    assert results[0].chunk_id == 10
    assert results[0].document_title == "UTI Reporting"
    assert results[0].section_path == "Identifier consistency"


def test_keyword_retrieval_respects_limit():
    repository = FakeKnowledgeRepository()
    retriever = KeywordKnowledgeRetriever(repository=repository)

    results = retriever.retrieve(
        "reporting exceptions investigation",
        limit=1,
    )

    assert len(results) == 1


def test_keyword_retrieval_rejects_empty_query():
    retriever = KeywordKnowledgeRetriever(
        repository=FakeKnowledgeRepository()
    )

    try:
        retriever.retrieve("   ")
        assert False, "Expected ValueError"
    except ValueError as error:
        assert "Query cannot be empty" in str(error)


def test_keyword_retriever_closes_repository():
    repository = FakeKnowledgeRepository()
    retriever = KeywordKnowledgeRetriever(repository=repository)

    retriever.close()

    assert repository.closed

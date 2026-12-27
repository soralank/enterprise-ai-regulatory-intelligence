import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.app.main import app
from backend.app.services.knowledge_base_service import KnowledgeBaseService
from backend.app.services.knowledge_dependencies import (
    get_knowledge_base_service,
)
from backend.app.services.knowledge_repository import KnowledgeRepository
from backend.tools.semantic_evidence_retrieval import SemanticEvidenceChunk

client = TestClient(app)


@pytest.fixture
def knowledge_service(tmp_path):
    repository = KnowledgeRepository(
        f"sqlite:///{tmp_path / 'knowledge.sqlite3'}"
    )
    with repository._engine.begin() as connection:
        connection.exec_driver_sql("""
            CREATE TABLE eairi_knowledge_documents (
                id INTEGER PRIMARY KEY,
                source_key TEXT NOT NULL,
                document_version TEXT NOT NULL,
                title TEXT NOT NULL,
                source_uri TEXT,
                document_type TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                ingested_at TEXT
            )
        """)
        connection.exec_driver_sql("""
            CREATE TABLE eairi_knowledge_chunks (
                id INTEGER PRIMARY KEY,
                document_id INTEGER NOT NULL,
                chunk_index INTEGER NOT NULL,
                section_path TEXT,
                content TEXT NOT NULL,
                token_count INTEGER,
                created_at TEXT NOT NULL
            )
        """)
        connection.execute(
            text("""
                INSERT INTO eairi_knowledge_documents (
                    id, source_key, document_version, title, source_uri,
                    document_type, status, created_at, ingested_at
                )
                VALUES
                    (1, 'data/knowledge/uti.md', 'sha256:one',
                     'UTI Reporting', 'data/knowledge/uti.md', 'markdown',
                     'completed', '2026-12-27T10:00:00+00:00',
                     '2026-12-27T10:01:00+00:00'),
                    (2, 'data/knowledge/data-quality.md', 'sha256:two',
                     'Data Quality', 'data/knowledge/data-quality.md',
                     'markdown', 'completed',
                     '2026-12-27T09:00:00+00:00',
                     '2026-12-27T09:01:00+00:00')
            """)
        )
        connection.execute(
            text("""
                INSERT INTO eairi_knowledge_chunks (
                    id, document_id, chunk_index, section_path, content,
                    token_count, created_at
                )
                VALUES
                    (11, 1, 0, 'Reporting > Consistency',
                     'Both counterparties should use one UTI.', 8,
                     '2026-12-27T10:00:00+00:00'),
                    (12, 1, 1, 'Reporting > Exceptions',
                     'Investigate inconsistent identifiers.', 5,
                     '2026-12-27T10:00:01+00:00'),
                    (21, 2, 0, 'Counterparty validation',
                     'Validate counterparty identifiers.', 4,
                     '2026-12-27T09:00:00+00:00')
            """)
        )

    service = KnowledgeBaseService(repository)
    app.dependency_overrides[get_knowledge_base_service] = lambda: service
    yield service
    app.dependency_overrides.clear()
    service.close()


def test_knowledge_document_list_paginates_and_aggregates_chunk_counts(
    knowledge_service: KnowledgeBaseService,
) -> None:
    _ = knowledge_service
    first_page = client.get(
        "/api/v1/knowledge/documents",
        params={"page": 1, "page_size": 1},
    )
    second_page = client.get(
        "/api/v1/knowledge/documents",
        params={"page": 2, "page_size": 1},
    )

    assert first_page.status_code == 200
    first_payload = first_page.json()
    assert first_payload["total_count"] == 2
    assert first_payload["total_pages"] == 2
    assert first_payload["items"][0]["document_id"] == 1
    assert first_payload["items"][0]["chunk_count"] == 2
    assert first_payload["items"][0]["document_type"] == "markdown"
    assert first_payload["items"][0]["status"] == "completed"
    assert first_payload["items"][0]["ingested_at"]
    assert second_page.status_code == 200
    assert second_page.json()["items"][0]["document_id"] == 2


def test_knowledge_document_detail_paginates_chunks_and_returns_not_found(
    knowledge_service: KnowledgeBaseService,
) -> None:
    _ = knowledge_service
    response = client.get(
        "/api/v1/knowledge/documents/1",
        params={"chunk_page": 2, "chunk_page_size": 1},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["document"]["title"] == "UTI Reporting"
    assert payload["document"]["chunk_count"] == 2
    assert payload["chunks"]["page"] == 2
    assert payload["chunks"]["total_count"] == 2
    assert payload["chunks"]["items"] == [
        {
            "chunk_id": 12,
            "chunk_index": 1,
            "section_path": "Reporting > Exceptions",
            "content": "Investigate inconsistent identifiers.",
            "token_count": 5,
            "created_at": "2026-12-27T10:00:01Z",
        }
    ]

    missing = client.get("/api/v1/knowledge/documents/999")
    assert missing.status_code == 404


def test_knowledge_document_status_is_returned_from_persisted_value(
    knowledge_service: KnowledgeBaseService,
) -> None:
    with knowledge_service._repository._engine.begin() as connection:
        connection.execute(
            text("""
                UPDATE eairi_knowledge_documents
                SET status = 'failed'
                WHERE id = 1
            """)
        )

    response = client.get("/api/v1/knowledge/documents")

    assert response.status_code == 200
    assert response.json()["items"][0]["status"] == "failed"


class FakeRetriever:
    def __init__(self, *, semantic: bool) -> None:
        self.semantic = semantic
        self.calls: list[tuple[str, int]] = []

    def retrieve(
        self,
        query: str,
        *,
        limit: int = 3,
        similarity_threshold: float = 0.45,
    ) -> list[SemanticEvidenceChunk]:
        _ = similarity_threshold
        self.calls.append((query, limit))
        return [
            SemanticEvidenceChunk(
                chunk_id=11,
                document_id=1,
                document_title="UTI Reporting",
                section_path="Reporting > Consistency",
                source_uri="data/knowledge/uti.md",
                content="Both counterparties should use one UTI.",
                similarity=0.91 if self.semantic else None,
                keyword_score=None if self.semantic else 0.5,
            )
        ]


@pytest.mark.parametrize("mode", ["semantic", "keyword", "hybrid"])
def test_knowledge_search_uses_existing_retrieval_modes(
    mode: str,
    knowledge_service: KnowledgeBaseService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.app.services import knowledge_base_service

    semantic = FakeRetriever(semantic=True)
    keyword = FakeRetriever(semantic=False)
    monkeypatch.setattr(
        knowledge_base_service,
        "SemanticEvidenceRetriever",
        lambda repository: semantic,
    )
    monkeypatch.setattr(
        knowledge_base_service,
        "KeywordKnowledgeRetriever",
        lambda repository: keyword,
    )

    response = client.post(
        "/api/v1/knowledge/search",
        json={"query": "UTI consistency", "mode": mode, "limit": 2},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["mode"] == mode
    assert payload["items"][0]["document_id"] == 1
    assert payload["items"][0]["document_title"] == "UTI Reporting"
    assert payload["items"][0]["section_path"] == "Reporting > Consistency"
    assert payload["items"][0]["source_uri"] == "data/knowledge/uti.md"
    assert payload["items"][0]["content"] == (
        "Both counterparties should use one UTI."
    )
    assert (("UTI consistency", 2) in semantic.calls) is (
        mode in {"semantic", "hybrid"}
    )
    assert (("UTI consistency", 2) in keyword.calls) is (
        mode in {"keyword", "hybrid"}
    )
    if mode == "semantic":
        assert payload["items"][0]["similarity"] == 0.91
        assert payload["items"][0]["keyword_score"] is None
        assert payload["items"][0]["rrf_score"] is None
    elif mode == "keyword":
        assert payload["items"][0]["similarity"] is None
        assert payload["items"][0]["keyword_score"] == 0.5
        assert payload["items"][0]["rrf_score"] is None
    else:
        assert payload["items"][0]["similarity"] is None
        assert payload["items"][0]["keyword_score"] is None
        assert payload["items"][0]["rrf_score"] > 0


def test_knowledge_search_limit_defaults_to_ten_and_accepts_one_hundred(
    knowledge_service: KnowledgeBaseService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.app.services import knowledge_base_service

    semantic = FakeRetriever(semantic=True)
    monkeypatch.setattr(
        knowledge_base_service,
        "SemanticEvidenceRetriever",
        lambda repository: semantic,
    )

    default_limit = client.post(
        "/api/v1/knowledge/search",
        json={"query": "UTI consistency", "mode": "semantic"},
    )
    max_limit = client.post(
        "/api/v1/knowledge/search",
        json={"query": "UTI consistency", "mode": "semantic", "limit": 100},
    )

    assert default_limit.status_code == 200
    assert max_limit.status_code == 200
    assert semantic.calls == [
        ("UTI consistency", 10),
        ("UTI consistency", 100),
    ]


@pytest.mark.parametrize("limit", [0, 101])
def test_knowledge_search_rejects_out_of_range_limit(limit: int) -> None:
    response = client.post(
        "/api/v1/knowledge/search",
        json={
            "query": "UTI consistency",
            "mode": "semantic",
            "limit": limit,
        },
    )

    assert response.status_code == 422


def test_knowledge_search_rejects_empty_query() -> None:
    response = client.post(
        "/api/v1/knowledge/search",
        json={"query": "   ", "mode": "semantic"},
    )

    assert response.status_code == 422

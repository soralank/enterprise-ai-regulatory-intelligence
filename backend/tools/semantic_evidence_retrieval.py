from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field

from backend.app.services.embedding_service import EmbeddingService
from backend.app.services.knowledge_repository import KnowledgeRepository

DEFAULT_SIMILARITY_THRESHOLD = 0.45
DEFAULT_RESULT_LIMIT = 3


class QueryEmbeddingProvider(Protocol):
    def embed_text(self, text: str) -> list[float]: ...


class SemanticKnowledgeRepository(Protocol):
    def search_chunks(
        self,
        *,
        embedding: list[float],
        similarity_threshold: float,
        limit: int,
    ) -> list[dict[str, Any]]: ...

    def close(self) -> None: ...


class SemanticEvidenceChunk(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_id: int
    document_id: int
    document_title: str
    section_path: str | None
    source_uri: str | None
    content: str
    similarity: float = Field(ge=0, le=1)


class SemanticEvidenceRetriever:
    """Retrieve knowledge chunks using query embeddings and pgvector."""

    def __init__(
        self,
        repository: SemanticKnowledgeRepository | None = None,
        embedding_service: QueryEmbeddingProvider | None = None,
    ) -> None:
        self._repository = repository or KnowledgeRepository()
        self._embedding_service = embedding_service or EmbeddingService()

    def retrieve(
        self,
        query: str,
        *,
        limit: int = DEFAULT_RESULT_LIMIT,
        similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    ) -> list[SemanticEvidenceChunk]:
        if not query or not query.strip():
            raise ValueError("Semantic evidence query cannot be empty")
        if limit < 1:
            raise ValueError("Result limit must be greater than zero")
        if not 0 <= similarity_threshold <= 1:
            raise ValueError("Similarity threshold must be between zero and one")

        embedding = self._embedding_service.embed_text(query.strip())
        if not embedding:
            raise ValueError("Embedding provider returned an empty query vector")

        rows = self._repository.search_chunks(
            embedding=embedding,
            similarity_threshold=similarity_threshold,
            limit=limit,
        )
        return [
            SemanticEvidenceChunk.model_validate(row)
            for row in rows
        ]

    def close(self) -> None:
        self._repository.close()

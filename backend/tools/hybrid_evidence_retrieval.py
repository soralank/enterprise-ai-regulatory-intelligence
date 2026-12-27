
from typing import Protocol

from backend.tools.keyword_knowledge_retrieval import (
    KeywordKnowledgeRetriever,
)
from backend.tools.semantic_evidence_retrieval import (
    SemanticEvidenceChunk,
    SemanticEvidenceRetriever,
    DEFAULT_SIMILARITY_THRESHOLD,
    DEFAULT_RESULT_LIMIT,
)


DEFAULT_RRF_K = 60


class KnowledgeRetrieverProtocol(Protocol):
    def retrieve(
        self,
        query: str,
        *,
        limit: int = 3,
    ) -> list[SemanticEvidenceChunk]: ...

    def close(self) -> None: ...


class SemanticRetrieverProtocol(Protocol):
    def retrieve(
        self,
        query: str,
        *,
        limit: int = 3,
        similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    ) -> list[SemanticEvidenceChunk]: ...

    def close(self) -> None: ...


class HybridEvidenceRetriever:
    """Combine keyword and semantic rankings using Reciprocal Rank Fusion."""

    def __init__(
        self,
        keyword_retriever: KnowledgeRetrieverProtocol | None = None,
        semantic_retriever: SemanticRetrieverProtocol | None = None,
        rrf_k: int = DEFAULT_RRF_K,
        semantic_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    ) -> None:
        if rrf_k < 1:
            raise ValueError("RRF k must be greater than zero")

        if not 0 <= semantic_threshold <= 1:
            raise ValueError(
                "Semantic threshold must be between zero and one"
            )

        self.keyword_retriever = (
            keyword_retriever or KeywordKnowledgeRetriever()
        )
        self.semantic_retriever = (
            semantic_retriever or SemanticEvidenceRetriever()
        )

        self.rrf_k = rrf_k
        self.semantic_threshold = semantic_threshold

    def retrieve(
        self,
        query: str,
        *,
        limit: int = DEFAULT_RESULT_LIMIT,
    ) -> list[SemanticEvidenceChunk]:
        if not query or not query.strip():
            raise ValueError("Hybrid evidence query cannot be empty")

        if limit < 1:
            raise ValueError("Result limit must be greater than zero")

        query = query.strip()

        keyword_results = self.keyword_retriever.retrieve(
            query,
            limit=limit,
        )

        semantic_results = self.semantic_retriever.retrieve(
            query,
            limit=limit,
            similarity_threshold=self.semantic_threshold,
        )

        fused: dict[int, dict] = {}

        def add_result(
            chunk: SemanticEvidenceChunk,
            rank: int,
        ) -> None:
            chunk_id = chunk.chunk_id

            if chunk_id not in fused:
                fused[chunk_id] = {
                    "chunk": chunk,
                    "score": 0.0,
                }

            fused[chunk_id]["score"] += (
                1.0 / (self.rrf_k + rank)
            )

        for rank, chunk in enumerate(keyword_results, start=1):
            add_result(chunk, rank)

        for rank, chunk in enumerate(semantic_results, start=1):
            add_result(chunk, rank)

        ranked = sorted(
            fused.values(),
            key=lambda item: (
                -item["score"],
                item["chunk"].chunk_id,
            ),
        )

        return [
            SemanticEvidenceChunk(
                chunk_id=item["chunk"].chunk_id,
                document_id=item["chunk"].document_id,
                document_title=item["chunk"].document_title,
                section_path=item["chunk"].section_path,
                source_uri=item["chunk"].source_uri,
                content=item["chunk"].content,
                similarity=item["chunk"].similarity,
                keyword_score=item["chunk"].keyword_score,
                rrf_score=item["score"],
            )
            for item in ranked[:limit]
        ]

    def close(self) -> None:
        keyword_close = getattr(self.keyword_retriever, "close", None)
        if callable(keyword_close):
            keyword_close()

        semantic_close = getattr(self.semantic_retriever, "close", None)
        if callable(semantic_close):
            semantic_close()

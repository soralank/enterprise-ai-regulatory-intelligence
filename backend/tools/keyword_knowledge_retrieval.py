
import re
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from backend.app.services.knowledge_repository import KnowledgeRepository
from backend.tools.semantic_evidence_retrieval import SemanticEvidenceChunk


STOP_WORDS = {
    "and", "are", "for", "from", "must", "not",
    "that", "the", "this", "with", "what", "how",
    "could", "should", "would", "might",
}


class KeywordKnowledgeRepository(Protocol):
    def list_completed_chunks(self) -> Sequence[Mapping[str, Any]]: ...

    def close(self) -> None: ...


class KeywordKnowledgeRetriever:
    """Keyword-based retrieval over the persisted RAG knowledge corpus."""

    def __init__(
        self,
        repository: KeywordKnowledgeRepository | None = None,
    ) -> None:
        self._repository = (
            repository if repository is not None else KnowledgeRepository()
        )

    @staticmethod
    def _tokenize(value: str) -> set[str]:
        return {
            token
            for token in re.findall(r"[a-z0-9]+", value.lower())
            if len(token) > 2 and token not in STOP_WORDS
        }

    def retrieve(
        self,
        query: str,
        *,
        limit: int = 3,
    ) -> list[SemanticEvidenceChunk]:
        if not query.strip():
            raise ValueError("Query cannot be empty")

        if limit < 1:
            raise ValueError("Result limit must be greater than zero")

        query_terms = self._tokenize(query)

        if not query_terms:
            return []

        chunks = self._repository.list_completed_chunks()

        ranked: list[tuple[float, Mapping[str, Any]]] = []

        for chunk in chunks:
            searchable_text = " ".join(
                [
                    chunk["document_title"] or "",
                    chunk["section_path"] or "",
                    chunk["content"] or "",
                ]
            )

            content_terms = self._tokenize(searchable_text)
            matched_terms = query_terms.intersection(content_terms)

            if not matched_terms:
                continue

            # Normalized overlap score. This is a ranking score,
            # not a probability or semantic similarity.
            score = len(matched_terms) / len(query_terms)

            ranked.append((score, chunk))

        ranked.sort(
            key=lambda item: (
                -item[0],
                item[1]["chunk_id"],
            )
        )

        return [
            SemanticEvidenceChunk(
                chunk_id=chunk["chunk_id"],
                document_id=chunk["document_id"],
                document_title=chunk["document_title"],
                section_path=chunk["section_path"],
                source_uri=chunk["source_uri"],
                content=chunk["content"],
                keyword_score=score,
            )
            for score, chunk in ranked[:limit]
        ]

    def close(self) -> None:
        self._repository.close()

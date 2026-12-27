from backend.app.schemas.knowledge import (
    KnowledgeChunk,
    KnowledgeChunkListResponse,
    KnowledgeDocumentDetailResponse,
    KnowledgeDocumentListResponse,
    KnowledgeDocumentSummary,
    KnowledgeRetrievalMode,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
    KnowledgeSearchResult,
)
from backend.app.services.knowledge_repository import KnowledgeRepository
from backend.tools.hybrid_evidence_retrieval import HybridEvidenceRetriever
from backend.tools.keyword_knowledge_retrieval import KeywordKnowledgeRetriever
from backend.tools.semantic_evidence_retrieval import SemanticEvidenceRetriever


class KnowledgeBaseService:
    def __init__(self, repository: KnowledgeRepository) -> None:
        self._repository = repository
        self._semantic_retriever: SemanticEvidenceRetriever | None = None
        self._keyword_retriever: KeywordKnowledgeRetriever | None = None
        self._hybrid_retriever: HybridEvidenceRetriever | None = None

    def list_documents(
        self,
        *,
        page: int,
        page_size: int,
    ) -> KnowledgeDocumentListResponse:
        rows, total_count = self._repository.list_documents(
            page=page,
            page_size=page_size,
        )
        return KnowledgeDocumentListResponse(
            items=[
                KnowledgeDocumentSummary.model_validate(row)
                for row in rows
            ],
            page=page,
            page_size=page_size,
            total_count=total_count,
            total_pages=(total_count + page_size - 1) // page_size,
        )

    def get_document(
        self,
        *,
        document_id: int,
        chunk_page: int,
        chunk_page_size: int,
    ) -> KnowledgeDocumentDetailResponse | None:
        document, chunks, chunk_count = self._repository.get_document(
            document_id=document_id,
            chunk_page=chunk_page,
            chunk_page_size=chunk_page_size,
        )
        if document is None:
            return None

        return KnowledgeDocumentDetailResponse(
            document=KnowledgeDocumentSummary.model_validate(document),
            chunks=KnowledgeChunkListResponse(
                items=[
                    KnowledgeChunk.model_validate(chunk)
                    for chunk in chunks
                ],
                page=chunk_page,
                page_size=chunk_page_size,
                total_count=chunk_count,
                total_pages=(
                    (chunk_count + chunk_page_size - 1) // chunk_page_size
                ),
            ),
        )

    def search(
        self,
        request: KnowledgeSearchRequest,
    ) -> KnowledgeSearchResponse:
        retriever = self._get_retriever(request.mode)
        results = retriever.retrieve(request.query, limit=request.limit)
        score_field = {
            "semantic": "similarity",
            "keyword": "keyword_score",
            "hybrid": "rrf_score",
        }[request.mode]
        score_fields = {"similarity", "keyword_score", "rrf_score"}
        items = []
        for result in results:
            values = result.model_dump()
            for field in score_fields - {score_field}:
                values[field] = None
            items.append(KnowledgeSearchResult.model_validate(values))

        return KnowledgeSearchResponse(
            mode=request.mode,
            items=items,
        )

    def _get_retriever(
        self,
        mode: KnowledgeRetrievalMode,
    ) -> (
        SemanticEvidenceRetriever
        | KeywordKnowledgeRetriever
        | HybridEvidenceRetriever
    ):
        if mode == "semantic":
            if self._semantic_retriever is None:
                self._semantic_retriever = SemanticEvidenceRetriever(
                    repository=self._repository
                )
            return self._semantic_retriever

        if mode == "keyword":
            if self._keyword_retriever is None:
                self._keyword_retriever = KeywordKnowledgeRetriever(
                    repository=self._repository
                )
            return self._keyword_retriever

        if self._hybrid_retriever is None:
            if self._keyword_retriever is None:
                self._keyword_retriever = KeywordKnowledgeRetriever(
                    repository=self._repository
                )
            if self._semantic_retriever is None:
                self._semantic_retriever = SemanticEvidenceRetriever(
                    repository=self._repository
                )
            self._hybrid_retriever = HybridEvidenceRetriever(
                keyword_retriever=self._keyword_retriever,
                semantic_retriever=self._semantic_retriever,
            )
        return self._hybrid_retriever

    def close(self) -> None:
        self._repository.close()

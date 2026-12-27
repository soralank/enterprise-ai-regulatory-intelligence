from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

KnowledgeDocumentStatus = Literal[
    "pending",
    "processing",
    "completed",
    "failed",
]
KnowledgeRetrievalMode = Literal["semantic", "keyword", "hybrid"]


class KnowledgeDocumentSummary(BaseModel):
    document_id: int = Field(ge=1)
    source_key: str
    document_version: str
    title: str
    source_uri: str | None
    document_type: str
    status: KnowledgeDocumentStatus
    chunk_count: int = Field(ge=0)
    created_at: datetime
    ingested_at: datetime | None


class KnowledgeDocumentListResponse(BaseModel):
    items: list[KnowledgeDocumentSummary]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total_count: int = Field(ge=0)
    total_pages: int = Field(ge=0)


class KnowledgeChunk(BaseModel):
    chunk_id: int = Field(ge=1)
    chunk_index: int = Field(ge=0)
    section_path: str | None
    content: str
    token_count: int | None
    created_at: datetime


class KnowledgeChunkListResponse(BaseModel):
    items: list[KnowledgeChunk]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total_count: int = Field(ge=0)
    total_pages: int = Field(ge=0)


class KnowledgeDocumentDetailResponse(BaseModel):
    document: KnowledgeDocumentSummary
    chunks: KnowledgeChunkListResponse


class KnowledgeSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    mode: KnowledgeRetrievalMode
    limit: int = Field(default=10, ge=1, le=100)

    @field_validator("query")
    @classmethod
    def query_must_contain_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Query cannot be empty")
        return normalized


class KnowledgeSearchResult(BaseModel):
    chunk_id: int = Field(ge=1)
    document_id: int = Field(ge=1)
    document_title: str
    section_path: str | None
    source_uri: str | None
    content: str
    similarity: float | None = Field(default=None, ge=0, le=1)
    keyword_score: float | None = Field(default=None, ge=0, le=1)
    rrf_score: float | None = Field(default=None, ge=0)


class KnowledgeSearchResponse(BaseModel):
    mode: KnowledgeRetrievalMode
    items: list[KnowledgeSearchResult]

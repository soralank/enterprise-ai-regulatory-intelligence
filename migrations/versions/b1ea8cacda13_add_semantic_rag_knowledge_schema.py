"""add semantic RAG knowledge schema

Revision ID: b1ea8cacda13
Revises: 53c730771509
Create Date: 2026-12-14 22:51:13.850059

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b1ea8cacda13'
down_revision: Union[str, Sequence[str], None] = '53c730771509'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None



"""Add semantic RAG knowledge schema."""

from alembic import op


def upgrade() -> None:
    # pgvector is already installed in the regulatory_ai database.
    op.execute("""
        CREATE TABLE eairi_knowledge_documents (
            id BIGSERIAL PRIMARY KEY,
            source_key VARCHAR(512) NOT NULL,
            document_version VARCHAR(128) NOT NULL,
            title TEXT NOT NULL,
            source_uri TEXT,
            document_type VARCHAR(64) NOT NULL,
            checksum VARCHAR(64) NOT NULL,
            source_content TEXT NOT NULL,
            status VARCHAR(24) NOT NULL DEFAULT 'pending',
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            ingested_at TIMESTAMPTZ,
            CONSTRAINT uq_eairi_knowledge_source_checksum
                UNIQUE (source_key, checksum),
            CONSTRAINT ck_eairi_knowledge_document_status
                CHECK (status IN ('pending', 'processing', 'completed', 'failed'))
        )
    """)

    op.execute("""
        CREATE INDEX ix_eairi_knowledge_documents_source_key
        ON eairi_knowledge_documents (source_key)
    """)

    op.execute("""
        CREATE TABLE eairi_knowledge_chunks (
            id BIGSERIAL PRIMARY KEY,
            document_id BIGINT NOT NULL
                REFERENCES eairi_knowledge_documents(id)
                ON DELETE RESTRICT,
            chunk_index INTEGER NOT NULL,
            section_path TEXT,
            content TEXT NOT NULL,
            content_hash VARCHAR(64) NOT NULL,
            token_count INTEGER,
            embedding VECTOR(1536),
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT uq_eairi_knowledge_document_chunk
                UNIQUE (document_id, chunk_index),
            CONSTRAINT ck_eairi_knowledge_chunk_index
                CHECK (chunk_index >= 0)
        )
    """)

    op.execute("""
        CREATE INDEX ix_eairi_knowledge_chunks_document_id
        ON eairi_knowledge_chunks (document_id)
    """)

    op.execute("""
        CREATE INDEX ix_eairi_knowledge_chunks_embedding_hnsw
        ON eairi_knowledge_chunks
        USING hnsw (embedding vector_cosine_ops)
    """)

    op.execute("""
        CREATE TABLE eairi_retrieval_evaluations (
            id BIGSERIAL PRIMARY KEY,
            query TEXT NOT NULL,
            expected_chunk_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
            retrieved_chunk_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
            metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
            evaluator_version VARCHAR(64),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS eairi_retrieval_evaluations")
    op.execute("DROP TABLE IF EXISTS eairi_knowledge_chunks")
    op.execute("DROP TABLE IF EXISTS eairi_knowledge_documents")

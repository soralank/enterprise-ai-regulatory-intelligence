
import json
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url

from backend.app.core.config import settings

_SEARCH_CHUNKS_QUERY = text("""
    SELECT
        chunks.id AS chunk_id,
        documents.id AS document_id,
        documents.title AS document_title,
        chunks.section_path AS section_path,
        documents.source_uri AS source_uri,
        chunks.content AS content,
        GREATEST(
            0.0,
            LEAST(
                1.0,
                1 - (
                    chunks.embedding
                    <=> CAST(:embedding AS vector)
                )
            )
        ) AS similarity
    FROM eairi_knowledge_chunks AS chunks
    JOIN eairi_knowledge_documents AS documents
      ON documents.id = chunks.document_id
    WHERE documents.status = 'completed'
      AND chunks.embedding IS NOT NULL
      AND (
          chunks.embedding
          <=> CAST(:embedding AS vector)
      ) <= (1 - :similarity_threshold)
    ORDER BY
        chunks.embedding <=> CAST(:embedding AS vector)
    LIMIT :limit
""")


class KnowledgeRepository:
    """Persistence layer for versioned RAG knowledge documents."""

    def __init__(self, database_url: str | None = None) -> None:
        url = make_url(database_url or settings.database_url)

        if url.drivername in {"postgres", "postgresql"}:
            url = url.set(drivername="postgresql+psycopg")

        self._engine: Engine = create_engine(
            url,
            pool_pre_ping=True,
        )

    def ingest_document(
        self,
        *,
        source_key: str,
        document_version: str,
        title: str,
        source_uri: str,
        document_type: str,
        checksum: str,
        source_content: str,
        chunks: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Persist a document and its chunks exactly once per checksum."""

        with self._engine.begin() as connection:
            result = connection.execute(
                text("""
                    INSERT INTO eairi_knowledge_documents (
                        source_key,
                        document_version,
                        title,
                        source_uri,
                        document_type,
                        checksum,
                        source_content,
                        status,
                        metadata
                    )
                    VALUES (
                        :source_key,
                        :document_version,
                        :title,
                        :source_uri,
                        :document_type,
                        :checksum,
                        :source_content,
                        'processing',
                        CAST(:metadata AS jsonb)
                    )
                    ON CONFLICT (source_key, checksum) DO NOTHING
                    RETURNING id
                """),
                {
                    "source_key": source_key,
                    "document_version": document_version,
                    "title": title,
                    "source_uri": source_uri,
                    "document_type": document_type,
                    "checksum": checksum,
                    "source_content": source_content,
                    "metadata": json.dumps({}),
                },
            )

            document_id = result.scalar_one_or_none()

            if document_id is None:
                existing_id = connection.execute(
                    text("""
                        SELECT id
                        FROM eairi_knowledge_documents
                        WHERE source_key = :source_key
                          AND checksum = :checksum
                    """),
                    {
                        "source_key": source_key,
                        "checksum": checksum,
                    },
                ).scalar_one()

                return {
                    "document_id": existing_id,
                    "status": "already_ingested",
                    "chunks_created": 0,
                }

            for chunk in chunks:
                embedding = chunk["embedding"]

                if not embedding:
                    raise ValueError("Chunk embedding cannot be empty")

                connection.execute(
                    text("""
                        INSERT INTO eairi_knowledge_chunks (
                            document_id,
                            chunk_index,
                            section_path,
                            content,
                            content_hash,
                            token_count,
                            embedding,
                            metadata
                        )
                        VALUES (
                            :document_id,
                            :chunk_index,
                            :section_path,
                            :content,
                            :content_hash,
                            :token_count,
                            CAST(:embedding AS vector),
                            CAST(:metadata AS jsonb)
                        )
                    """),
                    {
                        "document_id": document_id,
                        "chunk_index": chunk["chunk_index"],
                        "section_path": chunk.get("section_path"),
                        "content": chunk["content"],
                        "content_hash": chunk["content_hash"],
                        "token_count": chunk.get("token_count"),
                        "embedding": (
                            "[" + ",".join(map(str, embedding)) + "]"
                        ),
                        "metadata": json.dumps(
                            chunk.get("metadata", {})
                        ),
                    },
                )

            connection.execute(
                text("""
                    UPDATE eairi_knowledge_documents
                    SET status = 'completed',
                        ingested_at = NOW()
                    WHERE id = :document_id
                """),
                {"document_id": document_id},
            )

            return {
                "document_id": document_id,
                "status": "completed",
                "chunks_created": len(chunks),
            }

    def save_retrieval_evaluation(
        self,
        *,
        query: str,
        expected_chunk_ids: list[int],
        retrieved_chunk_ids: list[int],
        metrics: dict[str, float],
        evaluator_version: str = "v1",
    ) -> None:
        """Persist one retrieval evaluation."""

        with self._engine.begin() as connection:
            connection.execute(
                text("""
                    INSERT INTO eairi_retrieval_evaluations (
                        query,
                        expected_chunk_ids,
                        retrieved_chunk_ids,
                        metrics,
                        evaluator_version
                    )
                    VALUES (
                        :query,
                        CAST(:expected_chunk_ids AS jsonb),
                        CAST(:retrieved_chunk_ids AS jsonb),
                        CAST(:metrics AS jsonb),
                        :evaluator_version
                    )
                """),
                {
                    "query": query,
                    "expected_chunk_ids": json.dumps(expected_chunk_ids),
                    "retrieved_chunk_ids": json.dumps(retrieved_chunk_ids),
                    "metrics": json.dumps(metrics),
                    "evaluator_version": evaluator_version,
                },
            )

    def search_chunks(
        self,
        *,
        embedding: list[float],
        similarity_threshold: float,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Return completed knowledge chunks ranked by cosine similarity."""

        if not embedding:
            raise ValueError("Query embedding cannot be empty")

        if limit < 1:
            raise ValueError("Result limit must be greater than zero")

        if not 0 <= similarity_threshold <= 1:
            raise ValueError(
                "Similarity threshold must be between zero and one"
            )

        vector = "[" + ",".join(map(str, embedding)) + "]"

        with self._engine.connect() as connection:
            rows = connection.execute(
                _SEARCH_CHUNKS_QUERY,
                {
                    "embedding": vector,
                    "similarity_threshold": similarity_threshold,
                    "limit": limit,
                },
            ).mappings().all()

        return [dict(row) for row in rows]
    
    
    
    def get_chunk_ids_for_sections(
        self,
        section_paths: list[str],
    ) -> dict[str, list[int]]:
        """Resolve leaf section names to persisted chunk IDs."""

        if not section_paths:
            return {}

        with self._engine.connect() as connection:
            rows = connection.execute(
                text("""
                    SELECT
                        section_path,
                        array_agg(id ORDER BY id) AS chunk_ids
                    FROM eairi_knowledge_chunks
                    WHERE section_path IS NOT NULL
                      AND split_part(
                          section_path,
                          ' > ',
                          array_length(
                              string_to_array(section_path, ' > '),
                              1
                          )
                      ) = ANY(:section_paths)
                    GROUP BY section_path
                """),
                {"section_paths": section_paths},
            ).mappings().all()

        result = {}

        for row in rows:
            leaf_section = row["section_path"].split(" > ")[-1]
            result.setdefault(leaf_section, []).extend(
                row["chunk_ids"]
            )

        return result


    def list_completed_chunks(self) -> list[dict[str, Any]]:
        """Return all chunks belonging to completed knowledge documents."""

        query = text("""
            SELECT
                chunks.id AS chunk_id,
                documents.id AS document_id,
                documents.title AS document_title,
                chunks.section_path AS section_path,
                documents.source_uri AS source_uri,
                chunks.content AS content
            FROM eairi_knowledge_chunks AS chunks
            JOIN eairi_knowledge_documents AS documents
              ON documents.id = chunks.document_id
            WHERE documents.status = 'completed'
            ORDER BY chunks.id
        """)

        with self._engine.connect() as connection:
            rows = connection.execute(query).mappings().all()

        return [dict(row) for row in rows]


    def close(self) -> None:
        self._engine.dispose()

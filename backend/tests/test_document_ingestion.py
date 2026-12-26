import hashlib
from pathlib import Path
from typing import Any

import pytest

from backend.app.services.document_ingestion import DocumentIngestionService


class FakeEmbeddingService:
    def __init__(self) -> None:
        self.inputs: list[str] = []

    def embed_text(self, text: str) -> list[float]:
        self.inputs.append(text)
        return [0.1, 0.2]


class FakeKnowledgeRepository:
    def __init__(self) -> None:
        self.documents: list[dict[str, Any]] = []

    def ingest_document(self, **document: Any) -> dict[str, Any]:
        self.documents.append(document)
        return {
            "document_id": len(self.documents),
            "status": "completed",
            "chunks_created": len(document["chunks"]),
        }

    def close(self) -> None:
        pass


def create_knowledge_directory(project_root: Path) -> Path:
    knowledge_directory = project_root / "data" / "knowledge"
    knowledge_directory.mkdir(parents=True)
    return knowledge_directory


def test_parse_sections_preserves_heading_hierarchy_and_excludes_heading_lines():
    sections = DocumentIngestionService._parse_sections(
        "# Reporting\nIntro text.\n"
        "## UTI consistency\nBoth sides use one UTI.\n"
        "### Exceptions\nIdentifiers can differ."
    )

    assert sections == [
        {
            "section_path": "Reporting",
            "content": "Intro text.",
        },
        {
            "section_path": "Reporting > UTI consistency",
            "content": "Both sides use one UTI.",
        },
        {
            "section_path": "Reporting > UTI consistency > Exceptions",
            "content": "Identifiers can differ.",
        },
    ]


def test_ingest_knowledge_directory_chunks_and_embeds_markdown(tmp_path):
    knowledge_directory = create_knowledge_directory(tmp_path)
    first_content = (
        "# UTI Reporting\n\n"
        "## Consistency\n\n"
        "Both counterparties should use the same identifier.\n\n"
        "Verify the source transaction before corrective action."
    )
    second_content = (
        "# Data Quality\n\n"
        "## Counterparties\n\n"
        "Validate counterparty identifiers before submission."
    )
    (knowledge_directory / "uti.md").write_text(first_content, encoding="utf-8")
    (knowledge_directory / "quality.md").write_text(second_content, encoding="utf-8")
    (knowledge_directory / "ignore.txt").write_text("not markdown", encoding="utf-8")

    repository = FakeKnowledgeRepository()
    embeddings = FakeEmbeddingService()
    service = DocumentIngestionService(
        repository=repository,
        embedding_service=embeddings,
        project_root=tmp_path,
        max_chunk_chars=90,
    )

    results = service.ingest_knowledge_directory()

    assert len(results) == 2
    assert results[0]["status"] == results[1]["status"] == "completed"
    assert [document["source_key"] for document in repository.documents] == [
        "data/knowledge/quality.md",
        "data/knowledge/uti.md",
    ]
    assert repository.documents[0]["title"] == "Data Quality"
    assert repository.documents[0]["document_type"] == "markdown"

    for document in repository.documents:
        assert document["document_version"] == f"sha256:{document['checksum']}"
        assert document["checksum"] == hashlib.sha256(
            document["source_content"].encode("utf-8")
        ).hexdigest()
        assert document["chunks"]
        for chunk in document["chunks"]:
            assert chunk["embedding"] == [0.1, 0.2]
            assert chunk["section_path"]
            assert chunk["content_hash"] == hashlib.sha256(
                chunk["content"].encode("utf-8")
            ).hexdigest()
            assert len(chunk["content"]) <= 90

    assert len(embeddings.inputs) == sum(
        len(document["chunks"]) for document in repository.documents
    )


def test_ingest_file_rejects_paths_outside_knowledge_directory(tmp_path):
    create_knowledge_directory(tmp_path)
    outside_path = tmp_path / "secret.md"
    outside_path.write_text("# Not knowledge", encoding="utf-8")
    service = DocumentIngestionService(
        repository=FakeKnowledgeRepository(),
        embedding_service=FakeEmbeddingService(),
        project_root=tmp_path,
    )

    with pytest.raises(ValueError, match="inside data/knowledge"):
        service.ingest_file(outside_path)


def test_ingest_file_rejects_non_markdown_files(tmp_path):
    knowledge_directory = create_knowledge_directory(tmp_path)
    file_path = knowledge_directory / "notes.txt"
    file_path.write_text("not markdown", encoding="utf-8")
    service = DocumentIngestionService(
        repository=FakeKnowledgeRepository(),
        embedding_service=FakeEmbeddingService(),
        project_root=tmp_path,
    )

    with pytest.raises(ValueError, match=".md extension"):
        service.ingest_file(file_path)


def test_empty_document_fails_before_embedding_or_persistence(tmp_path):
    knowledge_directory = create_knowledge_directory(tmp_path)
    file_path = knowledge_directory / "empty.md"
    file_path.write_text(" \n", encoding="utf-8")
    repository = FakeKnowledgeRepository()
    embeddings = FakeEmbeddingService()
    service = DocumentIngestionService(
        repository=repository,
        embedding_service=embeddings,
        project_root=tmp_path,
    )

    with pytest.raises(ValueError, match="empty"):
        service.ingest_file(file_path)

    assert repository.documents == []
    assert embeddings.inputs == []

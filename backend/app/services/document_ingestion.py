import hashlib
import re
from pathlib import Path
from typing import Any, Protocol

from backend.app.services.embedding_service import EmbeddingService
from backend.app.services.knowledge_repository import KnowledgeRepository

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_KNOWLEDGE_DIRECTORY = PROJECT_ROOT / "data" / "knowledge"

CHUNK_SIZE = 1800
CHUNK_OVERLAP = 200


class EmbeddingProvider(Protocol):
    def embed_text(self, text: str) -> list[float]: ...


class KnowledgeDocumentRepository(Protocol):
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
    ) -> dict[str, Any]: ...

    def close(self) -> None: ...


class DocumentIngestionService:
    """Parse, chunk, embed, and persist Markdown knowledge documents."""

    def __init__(
        self,
        repository: KnowledgeDocumentRepository | None = None,
        embedding_service: EmbeddingProvider | None = None,
        project_root: Path | None = None,
        max_chunk_chars: int = CHUNK_SIZE,
        overlap_chars: int | None = None,
    ) -> None:
        if max_chunk_chars <= 0:
            raise ValueError("Invalid chunk size or overlap")
        if overlap_chars is None:
            overlap_chars = min(CHUNK_OVERLAP, max_chunk_chars // 4)
        if overlap_chars < 0:
            raise ValueError("Invalid chunk size or overlap")
        if overlap_chars >= max_chunk_chars:
            raise ValueError("Chunk overlap must be smaller than chunk size")

        self.repository = (
            repository if repository is not None else KnowledgeRepository()
        )
        self.embedding_service = (
            embedding_service
            if embedding_service is not None
            else EmbeddingService()
        )
        self.project_root = (
            project_root if project_root is not None else PROJECT_ROOT
        ).resolve()
        self.knowledge_directory = (
            self.project_root / "data" / "knowledge"
        ).resolve()
        self.max_chunk_chars = max_chunk_chars
        self.overlap_chars = overlap_chars

    def ingest_knowledge_directory(self) -> list[dict[str, Any]]:
        return self.ingest_directory()

    def ingest_directory(
        self,
        directory: Path | None = None,
    ) -> list[dict[str, Any]]:
        source_directory = (
            directory if directory is not None else self.knowledge_directory
        ).resolve()
        try:
            source_directory.relative_to(self.knowledge_directory)
        except ValueError as error:
            raise ValueError(
                "Only Markdown files inside data/knowledge can be ingested."
            ) from error

        if not source_directory.is_dir():
            raise FileNotFoundError(
                f"Knowledge directory not found: {source_directory}"
            )

        return [
            self.ingest_file(path)
            for path in sorted(source_directory.glob("*.md"))
        ]

    def ingest_file(self, path: Path) -> dict[str, Any]:
        document_path = path.resolve()
        if document_path.suffix.lower() != ".md":
            raise ValueError("Knowledge documents must use the .md extension.")

        try:
            relative_path = document_path.relative_to(self.knowledge_directory)
        except ValueError as error:
            raise ValueError(
                "Only Markdown files inside data/knowledge can be ingested."
            ) from error

        source_content = document_path.read_text(encoding="utf-8")
        if not source_content.strip():
            raise ValueError(f"Knowledge document is empty: {document_path}")

        checksum = self._sha256(source_content)
        source_key = (Path("data") / "knowledge" / relative_path).as_posix()
        title = self._document_title(source_content, document_path)
        sections = self._parse_sections(source_content)

        chunks: list[dict[str, Any]] = []
        for section in sections:
            section_chunks = self._chunk_section(
                section["content"],
                chunk_size=self.max_chunk_chars,
                overlap=self.overlap_chars,
            )
            for chunk_text in section_chunks:
                chunk_index = len(chunks)
                embedding = self.embedding_service.embed_text(chunk_text)
                chunks.append(
                    {
                        "chunk_index": chunk_index,
                        "section_path": section["section_path"],
                        "content": chunk_text,
                        "content_hash": self._sha256(chunk_text),
                        "token_count": max(1, len(chunk_text) // 4),
                        "embedding": embedding,
                        "metadata": {
                            "source_key": source_key,
                            "title": title,
                            "section_path": section["section_path"],
                            "document_type": "markdown",
                        },
                    }
                )

        return self.repository.ingest_document(
            source_key=source_key,
            document_version=f"sha256:{checksum}",
            title=title,
            source_uri=source_key,
            document_type="markdown",
            checksum=checksum,
            source_content=source_content,
            chunks=chunks,
        )

    @staticmethod
    def _document_title(content: str, path: Path) -> str:
        for line in content.splitlines():
            if line.startswith("# "):
                return line[2:].strip()

        return path.stem.replace("-", " ").title()

    
    
    @staticmethod
    def _parse_sections(content: str) -> list[dict[str, str]]:
        sections: list[dict[str, str]] = []
        heading_stack: list[str] = []
        current_lines: list[str] = []

        def save_section() -> None:
            body_lines = []

            for line in current_lines:
                if re.match(r"^\s*#{1,6}\s+", line):
                    continue
                body_lines.append(line)

            body = "\n".join(body_lines).strip()

            if not body:
                return

            section_path = " > ".join(heading_stack) or "Introduction"

            sections.append({
                "section_path": section_path,
                "content": body,
            })

        for line in content.splitlines():
            heading = re.match(r"^(#{1,6})\s+(.+)$", line)

            if heading:
                save_section()

                level = len(heading.group(1))
                heading_text = heading.group(2).strip()

                heading_stack[:] = heading_stack[:level - 1]
                heading_stack.append(heading_text)

                current_lines = [line]
            else:
                current_lines.append(line)

        save_section()

        return sections


    @staticmethod
    def _chunk_section(
        content: str,
        chunk_size: int = CHUNK_SIZE,
        overlap: int = CHUNK_OVERLAP,
    ) -> list[str]:
        content = content.strip()
        if not content:
            return []
        if chunk_size <= 0 or overlap < 0 or overlap >= chunk_size:
            raise ValueError("Invalid chunk size or overlap")
        if len(content) <= chunk_size:
            return [content]

        paragraphs = [
            paragraph.strip()
            for paragraph in re.split(r"\n\s*\n", content)
            if paragraph.strip()
        ]
        units: list[str] = []
        for paragraph in paragraphs:
            if len(paragraph) <= chunk_size:
                units.append(paragraph)
                continue

            start = 0
            while start < len(paragraph):
                end = min(start + chunk_size, len(paragraph))
                units.append(paragraph[start:end].strip())
                if end == len(paragraph):
                    break
                start = end - overlap

        chunks: list[str] = []
        current = ""
        for unit in units:
            candidate = f"{current}\n\n{unit}" if current else unit
            if len(candidate) <= chunk_size:
                current = candidate
                continue
            if current:
                chunks.append(current)
            current = unit

        if current:
            chunks.append(current)
        return chunks

    @staticmethod
    def _sha256(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def close(self) -> None:
        self.repository.close()

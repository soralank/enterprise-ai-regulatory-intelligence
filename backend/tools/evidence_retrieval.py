import re
from pathlib import Path

from backend.app.schemas.investigation import (
    EvidenceDocument,
    ValidatedExceptionRecord,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DOCUMENT_PATHS = (
    "docs/requirements.md",
    "docs/architecture.md",
    "docs/architecture-decisions.md",
    "docs/security-model.md",
)
STOP_WORDS = {
    "and",
    "are",
    "for",
    "from",
    "must",
    "not",
    "that",
    "the",
    "this",
    "with",
}


class EvidenceRetriever:
    def __init__(self, project_root: Path = PROJECT_ROOT) -> None:
        self._sections = self._load_sections(project_root)

    def retrieve(
        self,
        record: ValidatedExceptionRecord,
        limit: int = 3,
    ) -> list[EvidenceDocument]:
        exception = record.exception
        query = f"{exception.code.value} {exception.field} {exception.message}"
        query_terms = {
            term
            for term in re.findall(r"[a-z0-9]+", query.lower())
            if len(term) > 2 and term not in STOP_WORDS
        }

        ranked: list[tuple[int, EvidenceDocument]] = []
        for document in self._sections:
            content_terms = set(
                re.findall(
                    r"[a-z0-9]+",
                    f"{document.title} {document.excerpt}".lower(),
                )
            )
            score = len(query_terms & content_terms)
            if score:
                ranked.append((score, document))

        ranked.sort(key=lambda result: (-result[0], result[1].source_uri))
        return [document for _, document in ranked[:limit]]

    @staticmethod
    def _load_sections(project_root: Path) -> list[EvidenceDocument]:
        sections: list[EvidenceDocument] = []
        for relative_path in DOCUMENT_PATHS:
            path = project_root / relative_path
            content = path.read_text(encoding="utf-8")
            current_title = path.name
            current_lines: list[str] = []

            def append_section() -> None:
                excerpt = "\n".join(current_lines).strip()
                if not excerpt:
                    return
                slug = re.sub(
                    r"[^a-z0-9]+",
                    "-",
                    current_title.lower(),
                ).strip("-")
                sections.append(
                    EvidenceDocument(
                        evidence_id=f"{relative_path}#{slug}",
                        title=current_title,
                        source_uri=f"{relative_path}#{slug}",
                        excerpt=excerpt[:2000],
                    )
                )

            for line in content.splitlines():
                if line.startswith("#"):
                    append_section()
                    current_title = line.lstrip("# ").strip() or path.name
                    current_lines = [line]
                else:
                    current_lines.append(line)
            append_section()

        return sections

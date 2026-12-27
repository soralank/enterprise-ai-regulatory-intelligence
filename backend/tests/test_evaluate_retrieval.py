from backend.scripts.evaluate_retrieval import evaluate_retriever
from backend.tools.semantic_evidence_retrieval import SemanticEvidenceChunk


class RecordingEvaluationRepository:
    def __init__(self) -> None:
        self.saved: list[dict[str, object]] = []

    def save_retrieval_evaluation(
        self,
        *,
        query: str,
        expected_chunk_ids: list[int],
        retrieved_chunk_ids: list[int],
        metrics: dict[str, float],
        evaluator_version: str,
    ) -> None:
        self.saved.append(
            {
                "query": query,
                "expected_chunk_ids": expected_chunk_ids,
                "retrieved_chunk_ids": retrieved_chunk_ids,
                "metrics": metrics,
                "evaluator_version": evaluator_version,
            }
        )


def make_chunk(chunk_id: int) -> SemanticEvidenceChunk:
    return SemanticEvidenceChunk(
        chunk_id=chunk_id,
        document_id=1,
        document_title="Reporting",
        section_path="Required fields",
        source_uri="reporting.md",
        content="Reporting content",
    )


def test_evaluator_requests_same_k_as_its_reported_metrics() -> None:
    requested_limits: list[int] = []
    requested_queries: list[str] = []
    repository = RecordingEvaluationRepository()

    def retrieve(query: str, limit: int) -> list[SemanticEvidenceChunk]:
        requested_queries.append(query)
        requested_limits.append(limit)
        return [make_chunk(1), make_chunk(2)]

    metrics = evaluate_retriever(
        name="semantic",
        version="semantic-test",
        retrieve=retrieve,
        cases=[
            {
                "id": "case-1",
                "query": "required reporting fields",
                "expected_sections": ["Required fields"],
            }
        ],
        section_chunks={"Required fields": [1]},
        repository=repository,
    )

    assert requested_limits == [5]
    assert requested_queries == ["required reporting fields"]
    assert metrics[0]["recall_at_5"] == 1
    assert metrics[0]["precision_at_5"] == 0.2
    assert repository.saved[0]["retrieved_chunk_ids"] == [1, 2]
    assert repository.saved[0]["evaluator_version"] == "semantic-test-top5"

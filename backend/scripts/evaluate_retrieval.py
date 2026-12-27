
import json
import statistics
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from backend.app.services.knowledge_repository import KnowledgeRepository
from backend.tools.keyword_knowledge_retrieval import (
    KeywordKnowledgeRetriever,
)
from backend.tools.semantic_evidence_retrieval import (
    SemanticEvidenceRetriever,
    DEFAULT_SIMILARITY_THRESHOLD,
    SemanticEvidenceChunk,
)
from backend.tools.hybrid_evidence_retrieval import (
    HybridEvidenceRetriever,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
EVALUATION_K = 5
EVALUATION_FILE = (
    PROJECT_ROOT
    / "data"
    / "knowledge"
    / "retrieval-evaluation.json"
)


class EvaluationRepository(Protocol):
    def save_retrieval_evaluation(
        self,
        *,
        query: str,
        expected_chunk_ids: list[int],
        retrieved_chunk_ids: list[int],
        metrics: dict[str, float],
        evaluator_version: str,
    ) -> None: ...


def calculate_metrics(
    expected_ids: set[int],
    retrieved_ids: list[int],
    k: int,
) -> dict[str, float]:
    """Calculate Recall@k, Precision@k and reciprocal rank."""

    if not expected_ids:
        raise ValueError("Expected evidence set cannot be empty")

    top_k = retrieved_ids[:k]

    relevant_retrieved = sum(
        1 for chunk_id in top_k
        if chunk_id in expected_ids
    )

    recall = relevant_retrieved / len(expected_ids)
    precision = relevant_retrieved / k

    reciprocal_rank = 0.0

    for rank, chunk_id in enumerate(retrieved_ids, start=1):
        if chunk_id in expected_ids:
            reciprocal_rank = 1.0 / rank
            break

    return {
        f"recall_at_{k}": recall,
        f"precision_at_{k}": precision,
        "mrr": reciprocal_rank,
    }


def load_evaluation_cases() -> list[dict[str, Any]]:
    with EVALUATION_FILE.open("r", encoding="utf-8") as file:
        cases = json.load(file)

    if not isinstance(cases, list) or not cases:
        raise ValueError(
            "Evaluation file must contain a non-empty list"
        )

    return cases


def evaluate_retriever(
    *,
    name: str,
    version: str,
    retrieve: Callable[[str, int], list[SemanticEvidenceChunk]],
    cases: list[dict[str, Any]],
    section_chunks: dict[str, list[int]],
    repository: EvaluationRepository,
) -> list[dict[str, float]]:
    all_metrics: list[dict[str, float]] = []

    print(f"\n{name.upper()} RETRIEVAL EVALUATION")
    print("=" * 75)

    for case in cases:
        query = case["query"]

        expected_ids = {
            chunk_id
            for section in case["expected_sections"]
            for chunk_id in section_chunks[section]
        }

        results = retrieve(query, EVALUATION_K)

        retrieved_ids = [
            result.chunk_id for result in results
        ]

        metrics = calculate_metrics(
            expected_ids=expected_ids,
            retrieved_ids=retrieved_ids,
            k=EVALUATION_K,
        )

        repository.save_retrieval_evaluation(
            query=query,
            expected_chunk_ids=sorted(expected_ids),
            retrieved_chunk_ids=retrieved_ids,
            metrics=metrics,
            evaluator_version=f"{version}-top5",
        )

        all_metrics.append(metrics)

        print(f"\n{case['id']}: {query}")
        print(f"Expected chunks:  {sorted(expected_ids)}")
        print(f"Retrieved chunks: {retrieved_ids}")

        print(
            f"Recall@{EVALUATION_K}: {metrics[f'recall_at_{EVALUATION_K}']:.3f} | "
            f"Precision@{EVALUATION_K}: {metrics[f'precision_at_{EVALUATION_K}']:.3f} | "
            f"MRR: {metrics['mrr']:.3f}"
        )

    return all_metrics


def print_aggregate_results(
    results: dict[str, list[dict[str, float]]],
) -> None:
    print("\n" + "=" * 75)
    print("RETRIEVAL COMPARISON")
    print("=" * 75)
    print(
        f"{'Retriever':<12}"
        f"{f'Recall@{EVALUATION_K}':>12}"
        f"{f'Precision@{EVALUATION_K}':>18}"
        f"{'MRR':>12}"
    )

    for name, metrics in results.items():
        recall = statistics.mean(
            item[f"recall_at_{EVALUATION_K}"] for item in metrics
        )

        precision = statistics.mean(
            item[f"precision_at_{EVALUATION_K}"] for item in metrics
        )

        mrr = statistics.mean(
            item["mrr"] for item in metrics
        )

        print(
            f"{name:<12}"
            f"{recall:>12.3f}"
            f"{precision:>15.3f}"
            f"{mrr:>12.3f}"
        )


def main() -> None:
    cases = load_evaluation_cases()

    repository = KnowledgeRepository()

    all_sections = sorted({
        section
        for case in cases
        for section in case["expected_sections"]
    })

    section_chunks = repository.get_chunk_ids_for_sections(
        all_sections
    )

    missing_sections = [
        section
        for section in all_sections
        if not section_chunks.get(section)
    ]

    if missing_sections:
        raise ValueError(
            "Expected sections not found in PostgreSQL: "
            + ", ".join(missing_sections)
        )

    keyword = KeywordKnowledgeRetriever()
    semantic = SemanticEvidenceRetriever()

    hybrid = HybridEvidenceRetriever(
        keyword_retriever=KeywordKnowledgeRetriever(),
        semantic_retriever=SemanticEvidenceRetriever(),
    )

    results: dict[str, list[dict[str, float]]] = {}

    try:
        results["keyword"] = evaluate_retriever(
            name="keyword",
            version="keyword-v1",
            retrieve=lambda query, limit: keyword.retrieve(
                query,
                limit=limit,
            ),
            cases=cases,
            section_chunks=section_chunks,
            repository=repository,
        )

        results["semantic"] = evaluate_retriever(
            name="semantic",
            version="semantic-v1",
            retrieve=lambda query, limit: semantic.retrieve(
                query,
                limit=limit,
                similarity_threshold=DEFAULT_SIMILARITY_THRESHOLD,
            ),
            cases=cases,
            section_chunks=section_chunks,
            repository=repository,
        )

        results["hybrid"] = evaluate_retriever(
            name="hybrid",
            version="hybrid-v1",
            retrieve=lambda query, limit: hybrid.retrieve(
                query,
                limit=limit,
            ),
            cases=cases,
            section_chunks=section_chunks,
            repository=repository,
        )

        print_aggregate_results(results)

        print(
            f"\nPersisted {sum(len(value) for value in results.values())} "
            "evaluation records to PostgreSQL."
        )

    finally:
        keyword.close()
        semantic.close()
        hybrid.close()
        repository.close()


if __name__ == "__main__":
    main()

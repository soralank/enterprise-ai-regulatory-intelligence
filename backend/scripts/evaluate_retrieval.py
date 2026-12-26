
import json
import statistics
from pathlib import Path
from typing import Any

from backend.app.services.knowledge_repository import KnowledgeRepository
from backend.tools.semantic_evidence_retrieval import (
    SemanticEvidenceRetriever,
    DEFAULT_RESULT_LIMIT,
    DEFAULT_SIMILARITY_THRESHOLD,
)


PROJECT_ROOT = Path(__file__).resolve().parents[2]
EVALUATION_FILE = (
    PROJECT_ROOT / "data" / "knowledge" / "retrieval-evaluation.json"
)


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
        1 for chunk_id in top_k if chunk_id in expected_ids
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
        raise ValueError("Evaluation file must contain a non-empty list")

    return cases


def main() -> None:
    cases = load_evaluation_cases()

    repository = KnowledgeRepository()
    retriever = SemanticEvidenceRetriever(repository=repository)

    all_metrics: list[dict[str, float]] = []

    try:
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

        print("\nSEMANTIC RETRIEVAL EVALUATION")
        print("=" * 65)

        for case in cases:
            query = case["query"]

            expected_ids = {
                chunk_id
                for section in case["expected_sections"]
                for chunk_id in section_chunks[section]
            }

            results = retriever.retrieve(
                query,
                limit=DEFAULT_RESULT_LIMIT,
                similarity_threshold=DEFAULT_SIMILARITY_THRESHOLD,
            )

            retrieved_ids = [
                result.chunk_id for result in results
            ]

            metrics = calculate_metrics(
                expected_ids=expected_ids,
                retrieved_ids=retrieved_ids,
                k=DEFAULT_RESULT_LIMIT,
            )

            repository.save_retrieval_evaluation(
                query=query,
                expected_chunk_ids=sorted(expected_ids),
                retrieved_chunk_ids=retrieved_ids,
                metrics=metrics,
                evaluator_version="semantic-v1",
            )

            all_metrics.append(metrics)

            print(f"\n{case['id']}: {query}")
            print(f"Expected chunks:  {sorted(expected_ids)}")
            print(f"Retrieved chunks: {retrieved_ids}")
            print(
                f"Recall@3: {metrics['recall_at_3']:.3f} | "
                f"Precision@3: {metrics['precision_at_3']:.3f} | "
                f"MRR: {metrics['mrr']:.3f}"
            )

        print("\n" + "=" * 65)
        print("AGGREGATE RESULTS")

        for metric_name in (
            "recall_at_3",
            "precision_at_3",
            "mrr",
        ):
            average = statistics.mean(
                item[metric_name] for item in all_metrics
            )
            print(f"{metric_name}: {average:.3f}")

        print(
            f"\nPersisted {len(all_metrics)} evaluation records "
            "to PostgreSQL."
        )

    finally:
        retriever.close()


if __name__ == "__main__":
    main()

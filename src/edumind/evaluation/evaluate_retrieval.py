"""Compare dense, sparse, and hybrid retrieval against labeled questions."""

from collections.abc import Callable
from dataclasses import dataclass

from edumind.evaluation.dataset import EvaluationQuestion
from edumind.evaluation.metrics import mean_reciprocal_rank, recall_at_k
from edumind.retrieval.models import RetrievalResult


@dataclass(frozen=True)
class RetrievalEvaluation:
    recall_at_k: float
    mrr: float


def evaluate_retriever(
    questions: list[EvaluationQuestion],
    retrieve: Callable[[str, str, int], list[RetrievalResult]],
    top_k: int = 5,
) -> RetrievalEvaluation:
    answerable = [question for question in questions if question.answerable]
    ranked = [retrieve(item.question, item.course_id, top_k) for item in answerable]
    recalls = [
        recall_at_k(results, set(item.relevant_keys), lambda result: result.key)
        for item, results in zip(answerable, ranked)
    ]
    reciprocal_ranks = [
        mean_reciprocal_rank([results], set(item.relevant_keys), lambda result: result.key)
        for item, results in zip(answerable, ranked)
    ]
    return RetrievalEvaluation(
        recall_at_k=sum(recalls) / len(recalls) if recalls else 0.0,
        mrr=sum(reciprocal_ranks) / len(reciprocal_ranks) if reciprocal_ranks else 0.0,
    )

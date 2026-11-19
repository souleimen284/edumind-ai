"""Basic retrieval metrics for labeled questions."""

from collections.abc import Callable, Iterable


def recall_at_k(results: Iterable[object], relevant_keys: set[str], key: Callable[[object], str]) -> float:
    return float(any(key(result) in relevant_keys for result in results))


def mean_reciprocal_rank(
    ranked_results: Iterable[Iterable[object]],
    relevant_keys: set[str],
    key: Callable[[object], str],
) -> float:
    reciprocal_ranks = []
    for results in ranked_results:
        reciprocal_ranks.append(
            next(
                (1 / rank for rank, result in enumerate(results, start=1) if key(result) in relevant_keys),
                0.0,
            )
        )
    return sum(reciprocal_ranks) / len(reciprocal_ranks) if reciprocal_ranks else 0.0

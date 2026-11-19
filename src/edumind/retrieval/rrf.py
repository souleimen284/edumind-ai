"""Reciprocal Rank Fusion."""

from collections import defaultdict

from .models import RetrievalResult


def reciprocal_rank_fusion(
    ranked_lists: list[list[RetrievalResult]], constant: int = 60, top_k: int | None = None
) -> list[RetrievalResult]:
    if constant <= 0:
        raise ValueError("RRF constant must be positive")
    combined: dict[str, RetrievalResult] = {}
    scores: defaultdict[str, float] = defaultdict(float)
    for results in ranked_lists:
        for rank, result in enumerate(results, start=1):
            combined.setdefault(result.key, result)
            scores[result.key] += 1 / (constant + rank)
    fused = []
    for result_key, result in combined.items():
        result.rrf_score = scores[result_key]
        result.score = scores[result_key]
        fused.append(result)
    fused.sort(key=lambda result: result.score, reverse=True)
    for rank, result in enumerate(fused, start=1):
        result.rank = rank
    return fused[:top_k] if top_k is not None else fused

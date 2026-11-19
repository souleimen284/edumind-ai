"""Optional local cross-encoder reranking."""

from .models import RetrievalResult


class CrossEncoderReranker:
    def __init__(self, model_name: str = "cross-encoder/ms-marco-MiniLM-L-6-v2") -> None:
        from sentence_transformers import CrossEncoder

        self._model = CrossEncoder(model_name)

    def rerank(
        self, question: str, results: list[RetrievalResult], top_k: int | None = None
    ) -> list[RetrievalResult]:
        if not results:
            return []
        scores = self._model.predict([(question, result.text) for result in results])
        ranked = sorted(zip(results, scores), key=lambda pair: float(pair[1]), reverse=True)
        output = []
        for rank, (result, score) in enumerate(ranked[:top_k], start=1):
            result.score = float(score)
            result.rank = rank
            output.append(result)
        return output

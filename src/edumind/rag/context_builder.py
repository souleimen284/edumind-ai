"""Context construction from retrieved chunks."""

from edumind.retrieval.models import RetrievalResult


def build_context(results: list[RetrievalResult], max_characters: int = 12000) -> str:
    if max_characters <= 0:
        raise ValueError("max_characters must be positive")
    sections: list[str] = []
    length = 0
    for result in results:
        section = (
            f"[Source: {result.source_filename}, page {result.page_number}]\n"
            f"{result.text}"
        )
        if length + len(section) > max_characters:
            break
        sections.append(section)
        length += len(section) + 2
    return "\n\n".join(sections)

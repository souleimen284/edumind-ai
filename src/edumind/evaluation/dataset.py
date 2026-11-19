"""Evaluation question data structures."""

from dataclasses import dataclass


@dataclass(frozen=True)
class EvaluationQuestion:
    question: str
    course_id: str
    relevant_keys: frozenset[str]
    answerable: bool = True


def sample_questions() -> list[EvaluationQuestion]:
    return [
        EvaluationQuestion("What is a function?", "math", frozenset()),
        EvaluationQuestion("Explain derivatives.", "math", frozenset()),
        EvaluationQuestion("What is an integral?", "math", frozenset()),
        EvaluationQuestion("What is a matrix?", "math", frozenset()),
        EvaluationQuestion("What is probability?", "math", frozenset()),
        EvaluationQuestion("What is a topic not covered by this book?", "math", frozenset(), False),
        EvaluationQuestion("Explain an equation.", "math", frozenset()),
        EvaluationQuestion("How do graphs work?", "math", frozenset()),
        EvaluationQuestion("Explain vectors.", "math", frozenset()),
        EvaluationQuestion("What is algebra?", "math", frozenset()),
    ]

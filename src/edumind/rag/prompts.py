"""Prompt templates for grounded answers."""


def question_prompt(question: str, context: str) -> str:
    return f"""You are a careful university tutor. Answer the student's question using only the course context below.
Explain clearly and distinguish statements supported by the course from any clarification.
Do not invent facts, citations, or page numbers. If the context is insufficient, say so plainly.
Return only valid JSON with exactly these fields:
{{"answer": "string", "insufficient_context": true or false}}

Student question:
{question}

Course context:
{context or "[No relevant course context was retrieved.]"}
"""

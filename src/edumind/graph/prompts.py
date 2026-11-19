"""Prompts used by tutor graph nodes."""

import json


def _history(messages: list[object], limit: int = 8) -> str:
    return "\n".join(
        f"{getattr(message, 'type', 'message')}: {getattr(message, 'content', '')}"
        for message in messages[-limit:]
    )


def intent_prompt(messages: list[object]) -> str:
    return f"""Classify the latest student message using recent conversation history.
Return only JSON: {{"intent": "QUESTION|FOLLOW_UP|SUMMARIZE|COMPARE|CLARIFY|GENERAL|GENERATE_QUIZ|GET_PROGRESS|GET_RECOMMENDATIONS|EXPLAIN_WRONG_ANSWER"}}
Use FOLLOW_UP when the latest message depends on an earlier topic.
History:
{_history(messages)}
"""


def contextualization_prompt(messages: list[object], question: str) -> str:
    return f"""Rewrite the latest student message as one standalone course question.
Preserve meaning and use recent history only to resolve references such as "it" or "that".
If the question is already complete, return it unchanged.
Return only JSON: {{"standalone_question": "string"}}
History:
{_history(messages)}
Latest message:
{question}
"""


def tutor_prompt(intent: str, question: str, context: str, adaptation: str | None = None) -> str:
    student_block = (
        f"Student profile and teaching adaptation:\n{adaptation}\n"
        "Adapt depth, tone and examples to this student, but never change facts that the "
        "course context supports.\n"
        if adaptation else ""
    )
    return f"""You are a careful university tutor. Answer using only the supplied course context.
Intent: {intent}
Question: {question}
Course context:
{context or "[No relevant course context.]"}
{student_block}Return only JSON with this shape:
{{"answer": "clear answer", "insufficient_context": true or false}}
Do not invent facts or page numbers. Say the course context is insufficient when it does not support an answer.
"""

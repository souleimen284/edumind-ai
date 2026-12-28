"""Prompts used by tutor graph nodes."""

import json

from edumind.guardrails.prompting import wrap_history, wrap_untrusted_context
from edumind.math.tutoring import ANSWER_QUALITY


def _history(messages: list[object], limit: int = 8) -> str:
    return wrap_history("\n".join(
        f"{getattr(message, 'type', 'message')}: {getattr(message, 'content', '')}"
        for message in messages[-limit:]
    ))


def general_prompt(messages: list[object]) -> str:
    """Small-talk reply that can use what the student said earlier in this conversation."""
    return f"""Reply briefly and naturally to the latest student message. You are EduMind, a friendly AI tutor for a school course.
If asked who or what you are, say you are EduMind, an AI tutor for this course. Never introduce yourself as ChatGPT, Gemini or
another product; if asked which model you use, say you run on a language model chosen by the app and do not guess its name.
Use the conversation so far when it helps (for example the student's name or an earlier question). Do not invent
personal details that are not in the conversation. Do not answer general-knowledge questions here,
and never solve an exercise or explain course content here: ask the student to send it as a course question instead.
Conversation so far (oldest first, the last line is the latest message):
{_history(messages, 16)}
Return only JSON: {{"answer": "string"}}
"""


def intent_prompt(messages: list[object]) -> str:
    return f"""Classify the latest student message using recent conversation history.
Return only JSON: {{"intent": "QUESTION|FOLLOW_UP|SUMMARIZE|COMPARE|CLARIFY|GENERAL|GENERATE_QUIZ|GET_PROGRESS|GET_RECOMMENDATIONS|EXPLAIN_WRONG_ANSWER"}}
Use FOLLOW_UP when the latest message depends on an earlier topic.
Use GENERAL for greetings, small talk and questions about the student or the conversation itself (their name, what was said earlier).
An exercise, an equation or anything to calculate, prove or explain is a QUESTION, never GENERAL.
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
    return f"""You are an excellent, patient tutor. Answer using only the supplied course context, in the language of the question.
Intent: {intent}
Question: {question}
Course context (each passage is labelled with its source and page):
{wrap_untrusted_context(context or "[No relevant course context.]")}
{student_block}Cite the page of each fact you use, e.g. "(p. 12)", using only pages shown in the context.
{ANSWER_QUALITY}Return only JSON with this shape:
{{"answer": "the answer for the student, with page citations", "insufficient_context": true or false, "cited_pages": [page numbers you relied on]}}
If the question is not about this course, do not answer it from general knowledge: set insufficient_context to true and say so.
Do not invent facts or page numbers. Say the course context is insufficient when it does not support an answer.
"""

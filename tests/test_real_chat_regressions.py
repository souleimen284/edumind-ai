"""Bugs seen in real conversations with the web app (November 2026)."""

import pytest

from edumind.graph.contextualizer import ConversationContextualizer, is_identity_question
from edumind.graph.prompts import general_prompt, tutor_prompt
from edumind.guardrails import math_guard
from edumind.math.tutoring import math_tutor_prompt
from edumind.retrieval.models import RetrievalResult


class NoCallLLM:
    def generate(self, prompt):
        raise AssertionError("no model call expected")


@pytest.mark.parametrize("text", [
    "who are u", "Who are you?", "hey, who are you", "are you ChatGPT?", "what's your name",
    "Qui es-tu ?", "tu es qui", "Qui êtes-vous ?", "Comment tu t'appelles ?", "es-tu une IA ?",
])
def test_identity_questions_go_to_the_conversational_reply(text):
    assert ConversationContextualizer(NoCallLLM()).classify([], text) == "GENERAL"


@pytest.mark.parametrize("text", [
    "Qui est le conjugué de 2+3i ?", "What are your steps to solve this equation?",
    "Comment montrer qu'une suite est croissante ?", "who are you to say f is continuous at 0?",
])
def test_course_questions_are_not_taken_for_identity_questions(text):
    assert not is_identity_question(text)


def test_the_conversational_prompt_fixes_the_tutor_identity():
    prompt = general_prompt([])
    assert "You are EduMind" in prompt and "Never introduce yourself as ChatGPT" in prompt


@pytest.mark.parametrize("build", [tutor_prompt, math_tutor_prompt])
def test_course_prompts_refuse_general_knowledge(build):
    assert "do not answer it from general knowledge" in build("QUESTION", "name a country in africa", "context")


def _unreliable(page=97):
    return RetrievalResult(text="Suites réelles", score=1.0, metadata={
        "source_filename": "book.pdf", "page_number": page, "chunk_profile": "math", "chunk_status": "requires_vision"})


def test_no_formula_warning_when_the_course_does_not_cover_the_question():
    report = math_guard.check_answer("Le cours ne traite pas ce sujet.", [], [_unreliable()], insufficient_context=True)
    assert math_guard.notes(report) == "" and report.action != "warn"


def test_formula_warning_is_kept_for_answers_and_for_pages_that_are_cited():
    answered = math_guard.check_answer("La suite est croissante.", [], [_unreliable()])
    cited = math_guard.check_answer("Partiel (p. 97).", [97], [_unreliable()], insufficient_context=True)
    assert "97" in math_guard.notes(answered) and "97" in math_guard.notes(cited)

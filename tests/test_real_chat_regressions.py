"""Bugs seen in real conversations with the web app (November and December 2026)."""

import json

import pytest

from edumind.graph.contextualizer import ConversationContextualizer, is_identity_question
from edumind.graph.prompts import general_prompt, tutor_prompt
from edumind.guardrails import math_guard
from edumind.guardrails.output_guard import OutputGuard
from edumind.math.tutoring import check_math_answer, math_tutor_prompt
from edumind.rag.jsonutil import repair_latex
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
    report = math_guard.check_answer("Le cours ne traite pas ce sujet.", [], [_unreliable()])
    assert math_guard.notes(report) == "" and report.action != "warn"


def test_formula_warning_is_kept_for_the_pages_the_answer_relies_on():
    for answer, cited in (("La suite est croissante.", [97]), ("La suite est croissante (p. 97).", [])):
        assert "97" in math_guard.notes(math_guard.check_answer(answer, cited, [_unreliable(), _unreliable(12)]))
        assert "12" not in math_guard.notes(math_guard.check_answer(answer, cited, [_unreliable(), _unreliable(12)]))


@pytest.mark.parametrize("text", ["Résoudre dans C l'équation z² - 2z + 5 = 0", "z² - 2z + 5 = 0", "Soit $f(x)=x^3$, dérivée ?",
                                  "3x + 1 < 7", "x^2+1=0 stp", "Déterminer la limite de la suite", "\\int_0^1 x dx"])
def test_an_exercise_is_never_treated_as_small_talk(text):
    # The model classified the first one as small talk and answered without the course.
    assert ConversationContextualizer(NoCallLLM()).classify([], text) == "QUESTION"


@pytest.mark.parametrize("text", ["Merci, j'ai compris le cours", "ça va bien ?", "Fais un quiz sur x^2 = 4"])
def test_other_messages_are_still_left_to_the_model(text):
    class General:
        def generate(self, prompt):
            return '{"intent": "GENERAL"}'
    assert ConversationContextualizer(General()).classify([], text) == "GENERAL"


@pytest.mark.parametrize("raw,fixed", [
    ("est $Delta = b^2-4ac$ et $sqrt{Delta}$", "est $\\Delta = b^2-4ac$ et $\\sqrt{\\Delta}$"),
    ("$\\Delta$ et $\\frac{\\pi}{2}$", "$\\Delta$ et $\\frac{\\pi}{2}$"),
    ("Le sin est Delta, pi.", "Le sin est Delta, pi."),
    ("$2pi sqrt{LC}$ ; $u_{max}$, $sinus$", "$2\\pi \\sqrt{LC}$ ; $u_{max}$, $sinus$"),
    ("Fin de phrase.\\\n\\\nSuite", "Fin de phrase.\n\nSuite"),
])
def test_backslashes_dropped_by_the_model_are_restored(raw, fixed):
    assert repair_latex(raw) == fixed and repair_latex(fixed) == fixed


def test_the_repair_reaches_the_tutor_answer():
    report = OutputGuard().check(json.dumps({"answer": "Si $Delta<0$ (p. 245)", "cited_pages": [245]}))
    assert report.reply.answer == "Si $\\Delta<0$ (p. 245)"


def test_naming_an_object_is_not_reported_as_an_unknown_formula():
    checks = check_math_answer("Le point $M_0(x_0, f(x_0))$ de $(C_f)$ vérifie $f(x)=x+41$.", [97], [_unreliable()])
    assert checks.formulas_not_in_context == ["f(x)=x+41"]


def test_the_formula_course_prompt_is_not_only_for_mathematics():
    prompt = math_tutor_prompt("QUESTION", "Qu'est-ce qu'un condensateur ?", "context")
    assert "physics" in prompt and "general knowledge not found in the pages" in prompt

"""Hint mode: small hint -> bigger hint -> full solution, without giving the answer away early."""

import json

import pytest
from fastapi.testclient import TestClient

from edumind.api.app import create_app
from edumind.config import Settings
from edumind.graph.contextualizer import ConversationContextualizer
from edumind.graph.hints import gives_away_answer
from edumind.graph.tutor_graph import TutorGraph
from tests.test_math_quiz import MathRetriever

EXERCISE = "Comment calculer la dérivée seconde de $f(x)=x^3$ ?"


class HintLLM:
    """Scripted replies in order; records every tutoring prompt."""

    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def generate(self, prompt):
        self.prompts.append(prompt)
        return self.replies.pop(0)


def reply(answer, final="$f''(x)=6x$", insufficient=False):
    return json.dumps({"answer": answer, "insufficient_context": insufficient, "cited_pages": [], "final_answer": final})


@pytest.fixture
def pages():
    return MathRetriever().retrieve("q", "math", 5)[0].page_number


def make(tmp_path, *replies):
    llm = HintLLM(*replies)
    tutor = TutorGraph(MathRetriever(), llm, tmp_path / "c.sqlite")
    http = TestClient(create_app(settings=Settings(quiz_database_path=tmp_path / "l.sqlite"), tutor=tutor))
    cid = http.post("/conversations", json={"course_id": "math"}).json()["conversation_id"]

    def send(message, level=None):
        return http.post(f"/conversations/{cid}/messages", json={"course_id": "math", "message": message, "help_level": level})
    return send, llm


def test_three_steps_keep_the_exercise_and_the_earlier_hints(tmp_path, pages):
    send, llm = make(tmp_path, reply(f"Pense à dériver deux fois (p. {pages})."), reply(f"Commence par $f'(x)$ (p. {pages})."),
                     reply(f"On trouve $f''(x)=6x$ (p. {pages})."))
    first = send(EXERCISE, 1).json()
    assert first["hint"] == {"level": 1} and "6x" not in first["answer"]
    second = send("Bigger hint", 2).json()
    assert second["hint"] == {"level": 2}
    assert EXERCISE in llm.prompts[1] and "Pense à dériver deux fois" in llm.prompts[1]
    third = send("Show the full solution", 3).json()
    assert third["hint"] == {"level": 3} and "6x" in third["answer"]
    assert EXERCISE in llm.prompts[2] and "Commence par" in llm.prompts[2] and "NEVER state the final result" not in llm.prompts[2]
    assert "final_answer" not in json.dumps([first, second, third])


def test_a_hint_that_contains_the_answer_is_regenerated(tmp_path, pages):
    send, llm = make(tmp_path, reply(f"C'est $f''(x) = 6x$ (p. {pages})."), reply(f"Dérive deux fois (p. {pages})."))
    body = send(EXERCISE, 1).json()
    assert "6x" not in body["answer"] and "Dérive deux fois" in body["answer"]
    assert "contained the final result" in llm.prompts[1]


def test_a_hint_that_still_contains_the_answer_is_withheld_but_help_can_continue(tmp_path, pages):
    leak = reply(f"C'est $f''(x)=6x$ (p. {pages}).")
    send, _ = make(tmp_path, leak, leak, reply(f"Dérive une première fois (p. {pages})."))
    body = send(EXERCISE, 1).json()
    assert "6x" not in body["answer"] and "sans donner la réponse" in body["answer"] and body["hint"] == {"level": 1}
    assert send("Bigger hint", 2).json()["hint"] == {"level": 2}


def test_a_hint_is_not_flagged_for_naming_an_expression_of_the_exercise(tmp_path, pages):
    send, _ = make(tmp_path, reply(f"Calcule $g'(x)+h'(x)$ (p. {pages})."), reply(f"On a $g'(x)+h'(x)$ (p. {pages})."))
    assert "formula_not_in_context" not in send(EXERCISE, 1).json()["guardrail"]["notes"]
    assert "formula_not_in_context" in send(EXERCISE).json()["guardrail"]["notes"]  # normal answers keep the check


def test_a_normal_question_has_no_hint_and_ends_the_exercise(tmp_path, pages):
    send, llm = make(tmp_path, reply(f"Dérive deux fois (p. {pages})."), reply(f"Réponse complète (p. {pages})."))
    send(EXERCISE, 1)
    normal = send("Comment montrer que la suite est croissante ?").json()
    assert normal["hint"] is None and "NEVER state the final result" not in llm.prompts[1]
    assert send("Bigger hint", 2).status_code == 400


def test_a_greeting_in_hint_mode_is_not_a_hint(tmp_path):
    send, _ = make(tmp_path, json.dumps({"answer": "Bonjour !"}))
    assert send("Bonjour", 1).json()["hint"] is None


def test_an_exercise_is_never_treated_as_small_talk(tmp_path, pages):
    """Real run, 2026-12-26: the model classified this as GENERAL and the reply gave the solutions."""
    send, llm = make(tmp_path, reply(f"Quel est le discriminant (p. {pages}) ?", final="z=1+2i ou z=1-2i"))
    body = send("Résoudre dans C l'équation z² - 2z + 5 = 0", 1).json()
    assert body["hint"] == {"level": 1} and body["sources"] and len(llm.prompts) == 1  # no classification call


@pytest.mark.parametrize("text", ["z² - 2z + 5 = 0", "Soit $f(x)=x^3$, dérivée ?", "3x + 1 < 7", "x^2+1=0 stp",
                                  "Déterminer la limite de la suite", "\\int_0^1 x dx"])
def test_exercises_are_recognised_without_the_model(text):
    assert ConversationContextualizer(HintLLM()).classify([], text) == "QUESTION"


@pytest.mark.parametrize("text", ["Merci, j'ai compris le cours", "ça va bien ?", "Fais un quiz sur x^2 = 4"])
def test_other_messages_are_still_left_to_the_model(text):
    llm = HintLLM(json.dumps({"intent": "GENERAL"}))
    assert ConversationContextualizer(llm).classify([], text) == "GENERAL"


def test_continuing_without_an_exercise_and_unknown_levels_are_rejected(tmp_path):
    send, llm = make(tmp_path)
    assert send("Bigger hint", 2).status_code == 400
    assert send(EXERCISE, 4).status_code == 422
    assert llm.prompts == []


def test_no_hint_step_when_the_course_does_not_cover_the_exercise(tmp_path):
    send, _ = make(tmp_path, reply("Le cours ne traite pas ce sujet.", insufficient=True))
    body = send(EXERCISE, 1).json()
    assert body["insufficient_context"] and body["hint"] is None


@pytest.mark.parametrize("hint,final,question,expected", [
    ("On obtient $x = 3$.", "x=3", "Résoudre 2x=6", True),
    ("Les solutions sont $z=1+2i$...", "z=1+2i ou z=1-2i", "Résoudre", True),
    ("Divise par 2.", "x=3", "Résoudre 2x=6", False),
    ("Pense à x=30 ?", "x=3", "Résoudre", False),
    ("Montre qu'elle est croissante.", "croissante", "Montrer que la suite est croissante", False),
    ("Il y a 2 étapes.", "2", "Combien ?", False),  # too short to prove anything
])
def test_answer_leak_detection(hint, final, question, expected):
    assert gives_away_answer(reply(hint, final), hint, question) is expected

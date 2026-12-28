"""Hints inside a quiz: two levels, saved, and never the answer."""

import json

import pytest
from fastapi.testclient import TestClient

from edumind.api.app import create_app
from edumind.config import Settings
from edumind.graph.tutor_graph import TutorGraph
from edumind.learning.hints import gives_away_answer
from tests.e2e_stub_backend import MCQ_OPTIONS, ScriptedLLM, StubRetriever


class HintLLM(ScriptedLLM):
    def __init__(self, *hints):
        self.hints, self.prompts = list(hints), []

    def generate(self, prompt):
        if "without giving the answer" not in prompt:
            return super().generate(prompt)
        self.prompts.append(prompt)
        hint = self.hints.pop(0)
        if isinstance(hint, Exception):
            raise hint
        return json.dumps({"hint": hint})


def start(tmp_path, *hints, kind="mcq"):
    llm = HintLLM(*hints)
    tutor = TutorGraph(StubRetriever(), llm, tmp_path / "c.sqlite")
    http = TestClient(create_app(settings=Settings(quiz_database_path=tmp_path / "l.sqlite"), tutor=tutor))
    quiz = http.post("/quizzes/generate", json={"student_id": "s1", "course_id": "math", "question_count": 1,
                                                "question_types": [kind]}).json()
    question = quiz["questions"][0]["id"]

    def ask(student="s1", quiz_id=quiz["id"], question_id=question):
        return http.post(f"/quizzes/{quiz_id}/questions/{question_id}/hint", json={"student_id": student})
    return http, quiz["id"], question, ask, llm


def test_two_hints_are_given_saved_and_shown_again(tmp_path):
    http, quiz, question, ask, llm = start(tmp_path, "Quand une expression s'annule-t-elle ?", "Écris l'équation à résoudre.")
    assert ask().json() == {"question_id": question, "hints": ["Quand une expression s'annule-t-elle ?"], "remaining": 1}
    assert ask().json()["remaining"] == 0
    assert "Quand une expression" in llm.prompts[1]
    assert len(ask().json()["hints"]) == 2 and len(llm.prompts) == 2  # a third click costs nothing
    reopened = http.get(f"/quizzes/{quiz}", params={"student_id": "s1"}).json()
    assert len(reopened["questions"][0]["hints"]) == 2


def test_a_hint_that_reveals_the_answer_is_rewritten_then_replaced_by_the_page(tmp_path):
    _, _, _, ask, llm = start(tmp_path, f"C'est {MCQ_OPTIONS[0]}.", "Pense au signe.", "La réponse B est fausse.", "x_0 = -1 bien sûr")
    assert ask().json()["hints"] == ["Pense au signe."]
    assert "gave the answer away" in llm.prompts[1]
    assert ask().json()["hints"][1].startswith("Relis la page 44 du livre")


def test_hints_do_not_change_the_score_and_stop_after_submission(tmp_path):
    http, quiz, question, ask, _ = start(tmp_path, "Pense au signe.")
    ask()
    result = http.post(f"/quizzes/{quiz}/submit", json={"student_id": "s1", "answers": {question: MCQ_OPTIONS[0]}}).json()
    assert result["percentage"] == 100
    assert ask().status_code == 409


def test_only_the_owner_gets_hints_for_questions_of_the_quiz(tmp_path):
    _, _, _, ask, llm = start(tmp_path)
    assert ask(student="other").status_code == 404 and ask(question_id="nope").status_code == 404
    assert ask(quiz_id="nope").status_code == 404 and llm.prompts == []


def test_a_model_failure_is_reported_and_no_hint_is_used_up(tmp_path):
    _, _, _, ask, _ = start(tmp_path, RuntimeError("HTTP 429"), "Pense au signe.")
    assert ask().status_code == 502
    assert ask().json()["remaining"] == 1


@pytest.mark.parametrize("hint,kind,answer,options,question,expected", [
    ("Donc $x=3$.", "short_answer", "$x = 3$", [], "Résoudre", True),
    ("Il y en a 2.", "short_answer", "2", [], "Combien ?", True),
    ("Regarde les 12 cas.", "short_answer", "2", [], "Combien ?", False),
    ("Utilise la formule du module.", "mcq", "$13$", ["$13$", "$5$"], "Module ?", False),
    ("Ce n'est pas $5$.", "mcq", "$13$", ["$13$", "$5$"], "Module ?", True),
    ("Regarde l'option B.", "mcq", "$13$", ["$13$", "$5$"], "Module ?", True),
    ("Cette phrase est vraie.", "true_false", "true", [], "Vrai ou faux ?", True),
    ("Relis la définition.", "true_false", "true", [], "Vrai ou faux ?", False),
    ("Elle est dérivable à droite puis à gauche sur un intervalle ouvert.", "short_answer",
     "dérivable sur l'intervalle ouvert, à droite et à gauche", [], "Conditions ?", True),
])
def test_answer_leak_detection(hint, kind, answer, options, question, expected):
    assert gives_away_answer(hint, question, kind, answer, options) is expected

"""Phase 4 tests: the LangGraph tutor uses the student's learning profile."""

import json

import pytest
from fastapi.testclient import TestClient

from edumind.api.app import create_app
from edumind.config import Settings
from edumind.graph.adaptation import build_adaptation, find_focus_topic
from edumind.graph.learning_nodes import quiz_topic_from_message
from edumind.graph.tutor_graph import TutorGraph
from edumind.learning.db import create_session_factory
from edumind.learning.services import QuizService
from tests.test_grading import ScriptedLLM, question
from tests.test_profile import run_quiz
from tests.test_recommendations import RecordingRetriever


class TutorLLM(ScriptedLLM):
    """Scripted tutor LLM: controllable intent, records tutor prompts, still grades and generates quizzes."""

    def __init__(self):
        super().__init__([])
        self.intent = "QUESTION"
        self.standalone = ""
        self.tutor_prompts = []

    def generate(self, prompt):
        if "Classify the latest" in prompt:
            return json.dumps({"intent": self.intent})
        if "Rewrite the latest" in prompt:
            return json.dumps({"standalone_question": self.standalone})
        if prompt.startswith("Reply briefly"):
            return "You are welcome!"
        if "Return only JSON with this shape" in prompt:
            self.tutor_prompts.append(prompt)
            return json.dumps({"answer": "Here is an explanation.", "insufficient_context": False})
        return super().generate(prompt)


@pytest.fixture
def env(tmp_path):
    llm = TutorLLM()
    retriever = RecordingRetriever()
    learning = QuizService(create_session_factory(tmp_path / "learning.sqlite"), retriever, llm)
    graph = TutorGraph(retriever, llm, tmp_path / "conversations.sqlite", learning=learning)
    yield graph, llm, learning
    graph.close()


def make_weak(learning, llm, student="student-1", topic="derivatives"):
    for _ in range(3):
        run_quiz(learning, llm, [False, False], topic=topic, student=student)


def make_strong(learning, llm, student="student-2", topic="derivatives"):
    run_quiz(learning, llm, [True] * 5, topic=topic, student=student)
    run_quiz(learning, llm, [True] * 5, topic=topic, student=student)


# --- pure adaptation rules ----------------------------------------------------

def summary(topic, level="weak", status="on_track", missed=()):
    return {"topic": topic, "mastery_level": level, "mastery_score": 40.0, "status": status,
            "missed_concepts": [{"concept": name, "count": 2} for name in missed]}


def test_focus_topic_matches_by_name_or_shared_word():
    topics = [summary("derivatives"), summary("limits"), summary("calcul intégral")]

    assert find_focus_topic(topics, "How do I compute Derivatives of products?")["topic"] == "derivatives"
    assert find_focus_topic(topics, "Explain limits")["topic"] == "limits"
    assert find_focus_topic(topics, "Une intégrale, c'est quoi ? intégral")["topic"] == "calcul intégral"
    assert find_focus_topic(topics, "What is a matrix?") is None
    assert find_focus_topic([], "Explain derivatives") is None


def test_adaptation_style_follows_mastery_level():
    assert build_adaptation(summary("t", "weak"))["style"] == "foundational"
    assert build_adaptation(summary("t", "needs_practice"))["style"] == "foundational"
    assert build_adaptation(summary("t", "developing"))["style"] == "standard"
    assert build_adaptation(summary("t", "strong"))["style"] == "advanced"
    assert "step by step" in build_adaptation(summary("t", "weak"))["instructions"]
    assert "concise" in build_adaptation(summary("t", "strong"))["instructions"]


def test_adaptation_for_a_topic_with_too_little_data_is_standard_and_says_so():
    result = build_adaptation(summary("t", "insufficient_data"))

    assert result["style"] == "standard"
    assert "level is unknown" in result["instructions"]


def test_adaptation_mentions_trend_and_missed_concepts():
    result = build_adaptation(summary("t", "developing", "regressing", missed=["chain rule", "limits"]))

    assert "dropped" in result["instructions"]
    assert "chain rule, limits" in result["instructions"]


def test_quiz_topic_is_read_from_the_message():
    assert quiz_topic_from_message("Give me a quiz on limits") == "limits"
    assert quiz_topic_from_message("Can you test me on the chain rule?") == "chain rule"
    assert quiz_topic_from_message("Donne-moi un quiz sur les dérivées.") == "dérivées"
    assert quiz_topic_from_message("Quiz me") is None


# --- the tutor adapts its explanations ---------------------------------------------

def test_weak_student_gets_a_foundational_explanation(env):
    graph, llm, learning = env
    make_weak(learning, llm)

    state = graph.invoke("Explain derivatives", "math", "t1", student_id="student-1")

    assert state["adaptation"]["style"] == "foundational"
    assert state["adaptation"]["focus_topic"] == "derivatives"
    prompt = llm.tutor_prompts[-1]
    assert "Student profile and teaching adaptation" in prompt
    assert "step by step" in prompt


def test_strong_student_gets_an_advanced_explanation(env):
    graph, llm, learning = env
    make_strong(learning, llm)

    state = graph.invoke("Explain derivatives", "math", "t1", student_id="student-2")

    assert state["adaptation"]["style"] == "advanced"
    assert "concise" in llm.tutor_prompts[-1]


def test_same_question_is_explained_differently_to_different_students(env):
    graph, llm, learning = env
    make_weak(learning, llm, "weak-student")
    make_strong(learning, llm, "strong-student")

    graph.invoke("Explain derivatives", "math", "t-weak", student_id="weak-student")
    graph.invoke("Explain derivatives", "math", "t-strong", student_id="strong-student")

    assert llm.tutor_prompts[-2] != llm.tutor_prompts[-1]


def test_no_adaptation_without_a_student_or_history_or_matching_topic(env):
    graph, llm, learning = env
    make_weak(learning, llm)

    anonymous = graph.invoke("Explain derivatives", "math", "t1")
    newcomer = graph.invoke("Explain derivatives", "math", "t2", student_id="newcomer")
    off_topic = graph.invoke("What is a matrix?", "math", "t3", student_id="student-1")

    for state in (anonymous, newcomer, off_topic):
        assert state["adaptation"] == {"personalized": False}
    assert all("Student profile" not in prompt for prompt in llm.tutor_prompts)


def test_adaptation_does_not_leak_into_the_next_turn(env):
    graph, llm, learning = env
    make_weak(learning, llm)

    first = graph.invoke("Explain derivatives", "math", "t1", student_id="student-1")
    llm.intent = "GENERAL"
    second = graph.invoke("Thanks!", "math", "t1", student_id="student-1")
    llm.intent = "QUESTION"
    third = graph.invoke("Explain derivatives again", "math", "t1")

    assert first["adaptation"]["personalized"] is True
    assert second["adaptation"] == {}
    assert third["adaptation"] == {"personalized": False}
    assert "Student profile" not in llm.tutor_prompts[-1]


def test_graph_without_a_learning_service_still_answers_normally(tmp_path):
    llm = TutorLLM()
    graph = TutorGraph(RecordingRetriever(), llm, tmp_path / "conversations.sqlite")

    state = graph.invoke("Explain derivatives", "math", "t1", student_id="student-1")

    assert state["answer"] == "Here is an explanation."
    assert state["adaptation"] == {"personalized": False}
    graph.close()


# --- learning requests inside the chat --------------------------------------------

def test_progress_request_summarizes_the_students_real_results(env):
    graph, llm, learning = env
    make_weak(learning, llm)
    llm.intent = "GET_PROGRESS"

    state = graph.invoke("How am I doing?", "math", "t1", student_id="student-1")

    assert "derivatives: weak" in state["answer"]
    assert "consistently low" in state["answer"]
    assert "Topics that need attention: derivatives." in state["answer"]
    assert state["sources"] == []


def test_progress_request_without_history_or_student(env):
    graph, llm, learning = env
    llm.intent = "GET_PROGRESS"

    newcomer = graph.invoke("How am I doing?", "math", "t1", student_id="newcomer")
    anonymous = graph.invoke("How am I doing?", "math", "t2")

    assert "not completed any quizzes" in newcomer["answer"]
    assert anonymous["answer"] == "Progress is available through the student progress API."


def test_learning_requests_fall_back_when_no_learning_service_is_attached(tmp_path):
    llm = TutorLLM()
    llm.intent = "GET_RECOMMENDATIONS"
    graph = TutorGraph(RecordingRetriever(), llm, tmp_path / "conversations.sqlite")

    state = graph.invoke("What should I review?", "math", "t1", student_id="student-1")

    assert state["answer"] == "Recommendations are available through the student recommendations API."
    graph.close()


def test_recommendation_request_returns_evidence_and_course_pages(env):
    graph, llm, learning = env
    make_weak(learning, llm)
    llm.intent = "GET_RECOMMENDATIONS"

    state = graph.invoke("What should I review?", "math", "t1", student_id="student-1")

    assert "[high] Revisit the fundamentals of derivatives" in state["answer"]
    assert "Why: Mastery" in state["answer"]
    assert "Review: math.pdf p.42" in state["answer"]
    assert state["sources"][0]["page_number"] == 42


def test_recommendation_request_without_history_invents_nothing(env):
    graph, llm, learning = env
    llm.intent = "GET_RECOMMENDATIONS"

    state = graph.invoke("What should I review?", "math", "t1", student_id="newcomer")

    assert "no quiz history" in state["answer"]
    assert state["sources"] == []


def test_quiz_request_creates_an_adaptive_quiz_on_the_requested_topic(env):
    graph, llm, learning = env
    make_weak(learning, llm, topic="limits")
    llm.intent = "GENERATE_QUIZ"
    llm.questions = [question(f"chat quiz question {i}") for i in range(5)]
    before = len(learning.list_quizzes("student-1"))

    state = graph.invoke("Give me a quiz on limits", "math", "t1", student_id="student-1")

    quizzes = learning.list_quizzes("student-1")
    assert len(quizzes) == before + 1
    assert "easy quiz" in state["answer"]  # weak in limits -> foundational questions
    assert f"id: {quizzes[0]['id']}" in state["answer"]
    assert "chat quiz question 0" in state["answer"]
    assert "The derivative is the slope of the tangent line." not in state["answer"]  # no answer key
    assert learning.get(quizzes[0]["id"], "student-1")["topic"] == "limits"


def test_quiz_request_failure_is_reported_politely(env):
    graph, llm, learning = env
    llm.intent = "GENERATE_QUIZ"
    llm.questions = []  # the LLM returns an invalid quiz

    state = graph.invoke("Give me a quiz on limits", "math", "t1", student_id="student-1")

    assert "could not create a quiz" in state["answer"]
    assert learning.list_quizzes("student-1") == []


def test_wrong_answer_request_reviews_the_students_stored_mistakes(env):
    graph, llm, learning = env
    run_quiz(learning, llm, [True, False])
    llm.intent = "EXPLAIN_WRONG_ANSWER"

    state = graph.invoke("Why was my answer wrong?", "math", "t1", student_id="student-1")

    assert "Your answer: Area" in state["answer"]
    assert "Correct answer: Tangent slope" in state["answer"]
    assert "The derivative is the slope of the tangent line." in state["answer"]
    assert "math.pdf, page 10" in state["answer"]
    assert state["sources"][0]["page_number"] == 10
    assert state["answer"].count("Your answer:") == 1  # only the one wrong answer


def test_wrong_answer_request_without_mistakes(env):
    graph, llm, learning = env
    run_quiz(learning, llm, [True, True])
    llm.intent = "EXPLAIN_WRONG_ANSWER"

    state = graph.invoke("Why was my answer wrong?", "math", "t1", student_id="student-1")

    assert "nothing to review" in state["answer"]


# --- API ---------------------------------------------------------------------------

def test_api_accepts_an_optional_student_id_and_reports_personalization(tmp_path):
    llm = TutorLLM()
    graph = TutorGraph(RecordingRetriever(), llm, tmp_path / "conversations.sqlite")
    client = TestClient(create_app(Settings(quiz_database_path=tmp_path / "api.sqlite"), tutor=graph))
    assert graph.learning is not None  # the app attaches the learning service
    make_weak(graph.learning, llm)
    conversation = client.post("/conversations", json={"course_id": "math"}).json()["conversation_id"]
    url = f"/conversations/{conversation}/messages"

    personalized = client.post(url, json={"course_id": "math", "message": "Explain derivatives",
                                          "student_id": "student-1"})
    anonymous = client.post(url, json={"course_id": "math", "message": "Explain derivatives"})

    assert personalized.status_code == 200
    assert personalized.json()["personalization"]["style"] == "foundational"
    assert personalized.json()["personalization"]["focus_topic"] == "derivatives"
    assert anonymous.status_code == 200
    assert anonymous.json()["personalization"] is None
    assert anonymous.json()["answer"] == "Here is an explanation."
    graph.close()

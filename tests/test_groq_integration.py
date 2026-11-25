"""Groq as the LLM behind the tutor, quiz generation/validation, grading and math checks (mocked network)."""

import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from edumind.api.app import create_app
from edumind.config import Settings
from edumind.graph.contextualizer import ConversationContextualizer, is_obvious_course_question, looks_standalone
from edumind.graph.tutor_graph import TutorGraph
from edumind.rag import groq_provider
from edumind.rag.groq_provider import GroqProvider
from tests.test_llm_providers import StubGroq, completion, error
from tests.test_math_quiz import GOOD, MathLLM, MathRetriever, request, service, submit


class ChatAdapter:
    """Stands in for ChatGroq: routes the prompt to a scripted model, returns a Groq-style message."""

    def __init__(self, scripted):
        self.scripted = scripted

    def invoke(self, prompt):
        return SimpleNamespace(content=self.scripted.generate(prompt), response_metadata={"finish_reason": "stop"},
                               usage_metadata=None)


def groq_over(scripted):
    return GroqProvider("openai/gpt-oss-120b", api_key="k", client=ChatAdapter(scripted))


# -- tutor ------------------------------------------------------------------------------------------
ANSWER = {"answer": "La dérivée seconde $f''$ décrit la concavité de $f$ (page 140).", "insufficient_context": False}


def tutor_over(provider, tmp_path):
    return TutorGraph(MathRetriever(), provider, tmp_path / "c.sqlite")


def test_tutor_answers_a_french_course_question_with_one_groq_call(tmp_path):
    server = StubGroq([(200, completion(json.dumps(ANSWER)), {})])
    try:
        tutor = tutor_over(GroqProvider("openai/gpt-oss-120b", api_key="k", base_url=server.url), tmp_path)
        try:
            http = TestClient(create_app(settings=Settings(quiz_database_path=tmp_path / "l.sqlite"), tutor=tutor))
            response = http.post("/conversations/c1/messages",
                                 json={"course_id": "math", "message": "Qu'est-ce que la dérivée seconde ?"})
        finally:
            tutor.close()
    finally:
        server.close()
    body = response.json()
    assert response.status_code == 200
    assert "dérivée seconde" in body["answer"] and body["sources"]
    assert len(server.requests) == 1  # no classification call, no rewrite call


def test_daily_quota_is_a_502_with_the_reason_never_insufficient_context(tmp_path, monkeypatch):
    monkeypatch.setattr(groq_provider.time, "sleep", lambda _s: None)
    msg = "Rate limit reached for model openai/gpt-oss-120b on tokens per day (TPD): Limit 200000"
    server = StubGroq([error(msg, 429)])
    try:
        tutor = tutor_over(GroqProvider("openai/gpt-oss-120b", api_key="k", base_url=server.url), tmp_path)
        try:
            http = TestClient(create_app(settings=Settings(quiz_database_path=tmp_path / "l.sqlite"), tutor=tutor))
            response = http.post("/conversations/c1/messages",
                                 json={"course_id": "math", "message": "Qu'est-ce que la dérivée seconde ?"})
        finally:
            tutor.close()
    finally:
        server.close()
    assert response.status_code == 502
    detail = response.json()["detail"]
    assert "daily quota" in detail and "insufficient" not in detail.lower()
    assert len(server.requests) == 1  # a daily quota is not retried


def test_system_llm_endpoint_reports_provider_and_model_without_secrets(tmp_path):
    tutor = tutor_over(GroqProvider("openai/gpt-oss-120b", api_key="gsk_secret_value", client=ChatAdapter(None)), tmp_path)
    try:
        http = TestClient(create_app(settings=Settings(quiz_database_path=tmp_path / "l.sqlite"), tutor=tutor))
        response = http.get("/system/llm")
    finally:
        tutor.close()
    assert response.json() == {"provider": "groq", "model": "openai/gpt-oss-120b"}
    assert "gsk_secret_value" not in response.text


# -- quiz generation, validation, grading, math equivalence ------------------------------------------
def test_quiz_generation_math_verification_and_accents_through_groq(tmp_path):
    scripted = MathLLM([[GOOD]], solver=[{"index": 1, "answer": "6(2x+1)^2"}])
    quiz = service(tmp_path, groq_over(scripted)).generate(request())
    assert quiz["math_validation"]["verified_questions"] == 1
    assert quiz["questions"][0]["question_text"].startswith("Dérivée de")
    assert sum("Generate exactly" in p for p in scripted.prompts) == 1


def test_equivalent_answer_is_graded_without_a_groq_call_and_wrong_answer_uses_one(tmp_path):
    grade = {"score": 3, "feedback": "Il manque le facteur u'=2.", "missing_concepts": ["dérivée composée"]}
    scripted = MathLLM([[GOOD]], solver=[{"index": 1, "answer": "6(2x+1)^2"}], grades=[grade])
    svc = service(tmp_path, groq_over(scripted))
    quiz = svc.generate(request())
    calls = len(scripted.prompts)
    assert submit(svc, quiz, "6*(1+2x)^2")["correct_answers"] == 1
    assert len(scripted.prompts) == calls


def test_wrong_math_answer_is_graded_by_groq_with_accented_feedback(tmp_path):
    grade = {"score": 3, "feedback": "Il manque le facteur u'=2 (dérivée de la fonction interne).",
             "missing_concepts": ["dérivée composée"]}
    scripted = MathLLM([[GOOD]], solver=[{"index": 1, "answer": "6(2x+1)^2"}], grades=[grade])
    svc = service(tmp_path, groq_over(scripted))
    quiz = svc.generate(request())
    result = submit(svc, quiz, "3(2x+1)^2")
    assert result["incorrect_answers"] == 1
    assert "dérivée de la fonction interne" in result["evaluations"][0]["feedback"]
    assert "NOT equivalent" in scripted.prompts[-1]


# -- fewer model calls --------------------------------------------------------------------------------
class CountingLLM:
    def __init__(self, reply):
        self.reply, self.calls = reply, 0

    def generate(self, prompt):
        self.calls += 1
        return self.reply


def test_obvious_course_questions_skip_classification():
    llm = CountingLLM('{"intent": "QUESTION"}')
    contextualizer = ConversationContextualizer(llm)
    for question in ("Qu'est-ce que la dérivée seconde et un point d'inflexion ?",
                     "Comment calculer la limite de (2x+1)/(x-3) en l'infini",
                     "What is the derivative of a composite function?"):
        assert contextualizer.classify([object()], question) == "QUESTION"
    assert llm.calls == 0


def test_ambiguous_or_other_intent_messages_still_call_the_model():
    llm = CountingLLM('{"intent": "GENERATE_QUIZ"}')
    contextualizer = ConversationContextualizer(llm)
    assert contextualizer.classify([object()], "Fais-moi un quiz sur les dérivées s'il te plaît") == "GENERATE_QUIZ"
    assert contextualizer.classify([object()], "Pourquoi ?") == "GENERATE_QUIZ"  # too short to decide locally
    assert llm.calls == 2
    assert not is_obvious_course_question("Résume le chapitre sur les limites, merci beaucoup")


def test_rewrite_is_skipped_for_standalone_follow_up_but_used_for_references():
    llm = CountingLLM('{"standalone_question": "Quelle est la dérivée de x au carré ?"}')
    contextualizer = ConversationContextualizer(llm)
    history = [object(), object(), object()]
    standalone = "Quelle est la dérivée de la fonction cosinus sur R ?"
    assert looks_standalone(standalone)
    assert contextualizer.rewrite(history, standalone) == standalone and llm.calls == 0
    assert contextualizer.rewrite(history, "Et pour celui-ci ?").startswith("Quelle est la dérivée")
    assert llm.calls == 1

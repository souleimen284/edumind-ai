"""Small-talk replies are plain text, and plain greetings do not cost a model call."""

import json
import logging

from edumind.graph.contextualizer import ConversationContextualizer, is_plain_greeting
from edumind.graph.nodes import plain_reply
from edumind.rag import providers


def test_plain_reply_unwraps_json_the_provider_forced():
    assert plain_reply('{"reply": "Hi! How can I help you today?"}') == "Hi! How can I help you today?"
    assert plain_reply('{"answer": "Bonjour !"}') == "Bonjour !"
    assert plain_reply('{"salutation": "Salut, on révise ?"}') == "Salut, on révise ?"
    assert plain_reply('```json\n{"response": "OK"}\n```') == "OK"
    assert plain_reply('"Just a JSON string"') == "Just a JSON string"


def test_plain_reply_leaves_text_that_is_not_a_single_reply_unchanged():
    assert plain_reply("You are welcome!") == "You are welcome!"
    mixed = '{"a": "x", "b": "y"}'
    assert plain_reply(mixed) == mixed
    assert plain_reply('{"n": 3}') == '{"n": 3}'


class CountingLLM:
    def __init__(self):
        self.calls = 0

    def generate(self, prompt):
        self.calls += 1
        return json.dumps({"intent": "QUESTION"})


def test_greetings_are_classified_without_calling_the_model():
    llm = CountingLLM()
    contextualizer = ConversationContextualizer(llm)
    for text in ["Hi", "hello!", "  Bonjour. ", "Merci beaucoup !!", "thank you"]:
        assert contextualizer.classify([], text) == "GENERAL"
    assert llm.calls == 0


def test_real_questions_still_use_the_model():
    # Greeting mixed with an unclear request: not obviously a course question, so the model decides.
    llm = CountingLLM()
    assert ConversationContextualizer(llm).classify([], "Hi, can you help me?") == "QUESTION"
    assert llm.calls == 1
    assert not is_plain_greeting("hi what is a derivative")


def test_slow_or_retried_gemini_calls_are_logged_without_secrets(monkeypatch, caplog):
    from urllib.error import HTTPError

    class Response:
        def __init__(self, data): self.data = data
        def read(self): return self.data
        def __enter__(self): return self
        def __exit__(self, *args): return False

    attempts = []

    def fake_urlopen(request, timeout):
        attempts.append(1)
        if len(attempts) == 1:
            raise HTTPError("u", 503, "unavailable", {}, None)
        return Response(json.dumps({"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}).encode())

    monkeypatch.setattr(providers, "urlopen", fake_urlopen)
    monkeypatch.setattr(providers.time, "sleep", lambda s: None)
    with caplog.at_level(logging.WARNING, logger="edumind.llm"):
        providers.GeminiProvider("model-x", api_key="SECRETKEY123").generate("a private prompt")
    messages = " ".join(record.getMessage() for record in caplog.records)
    assert "1 retry" in messages and "model-x" in messages
    assert "SECRETKEY123" not in messages and "private prompt" not in messages
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="edumind.llm"):
        providers.GeminiProvider("model-x", api_key="k").generate("fast")  # attempts[1] succeeds at once
    assert not caplog.records


def test_a_hung_gemini_fails_within_the_budget_with_a_clear_error(monkeypatch):
    from urllib.error import URLError

    clock = {"now": 0.0}
    monkeypatch.setattr(providers.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(providers.time, "sleep", lambda s: clock.__setitem__("now", clock["now"] + s))
    seen = []

    def hanging_urlopen(request, timeout):
        seen.append(timeout)
        clock["now"] += timeout  # the connection hangs until the per-attempt timeout
        raise URLError("timed out, key=SECRETKEY123")

    monkeypatch.setattr(providers, "urlopen", hanging_urlopen)
    provider = providers.GeminiProvider("m", api_key="SECRETKEY123", max_retries=3, timeout=60, max_total_seconds=60)
    try:
        provider.generate("hi")
        raise AssertionError("expected a RuntimeError")
    except RuntimeError as error:
        assert "Gemini request failed" in str(error) and "SECRETKEY123" not in str(error)
    assert clock["now"] <= 62
    assert all(t <= 60 for t in seen)


def test_the_chat_provider_has_a_total_budget_but_vision_keeps_its_own_timeout(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    chat = providers.create_llm_provider("gemini", "m")
    assert chat.max_total_seconds == 60 and chat.timeout == 30 and chat.max_retries == 2
    assert providers.GeminiProvider("m", api_key="k", timeout=170).max_total_seconds is None


def test_message_endpoint_reports_a_gemini_failure_as_502_with_the_reason(tmp_path):
    from fastapi.testclient import TestClient

    from edumind.api.app import create_app
    from edumind.config import Settings
    from edumind.graph.tutor_graph import TutorGraph
    from tests.test_math_quiz import MathRetriever

    class DownLLM:
        def generate(self, prompt):
            raise RuntimeError("Gemini request failed: <urlopen error timed out>")

    tutor = TutorGraph(MathRetriever(), DownLLM(), tmp_path / "c.sqlite")
    try:
        http = TestClient(create_app(settings=Settings(quiz_database_path=tmp_path / "l.sqlite"), tutor=tutor))
        response = http.post("/conversations/c1/messages", json={"course_id": "math", "message": "hi"})
    finally:
        tutor.close()
    assert response.status_code == 502
    assert "Gemini request failed" in response.json()["detail"]


def test_a_model_failure_on_a_course_question_is_a_502_not_insufficient_context(tmp_path):
    from fastapi.testclient import TestClient

    from edumind.api.app import create_app
    from edumind.config import Settings
    from edumind.graph.tutor_graph import TutorGraph
    from tests.test_math_quiz import MathRetriever

    class QuotaLLM:
        def generate(self, prompt):
            raise RuntimeError("Gemini request failed: HTTP 429 (You exceeded your current quota)")

    tutor = TutorGraph(MathRetriever(), QuotaLLM(), tmp_path / "c.sqlite")
    try:
        http = TestClient(create_app(settings=Settings(quiz_database_path=tmp_path / "l.sqlite"), tutor=tutor))
        response = http.post("/conversations/c1/messages",
                             json={"course_id": "math", "message": "Qu'est-ce que la dérivée seconde ?"})
    finally:
        tutor.close()
    assert response.status_code == 502
    assert "HTTP 429" in response.json()["detail"]


def test_personal_messages_are_general_not_course_questions():
    from edumind.graph.contextualizer import is_personal_message

    llm = CountingLLM()
    contextualizer = ConversationContextualizer(llm)
    for text in ["what is my name", "Quel est mon nom ?", "Comment je m'appelle ?", "what did I say before?",
                 "qui suis-je", "my name is Souleimen"]:
        assert is_personal_message(text), text
        assert contextualizer.classify([object(), object()], text) == "GENERAL"
    assert llm.calls == 0
    assert not is_personal_message("Qu'est-ce que la dérivée seconde ?")


def test_conversational_reply_sees_the_conversation_history(tmp_path):
    from edumind.graph.tutor_graph import TutorGraph
    from tests.test_math_quiz import MathRetriever

    seen = []

    class HistoryLLM:
        def generate(self, prompt):
            seen.append(prompt)
            if "Classify the latest" in prompt:
                return json.dumps({"intent": "GENERAL"})
            name = "Souleimen" if "my name is Souleimen" in prompt else "inconnu"
            return json.dumps({"answer": f"Ton nom est {name}."})

    tutor = TutorGraph(MathRetriever(), HistoryLLM(), tmp_path / "c.sqlite")
    try:
        tutor.invoke("my name is Souleimen", "math", "conv1", None)
        state = tutor.invoke("what is my name", "math", "conv1", None)
    finally:
        tutor.close()
    assert state["answer"] == "Ton nom est Souleimen."
    assert state["sources"] == [] and state["insufficient_context"] is False
    assert "my name is Souleimen" in seen[-1] and "what is my name" in seen[-1]

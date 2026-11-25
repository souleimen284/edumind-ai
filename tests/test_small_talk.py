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
    llm = CountingLLM()
    assert ConversationContextualizer(llm).classify([], "Hi, what is a derivative?") == "QUESTION"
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

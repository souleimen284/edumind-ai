"""Provider selection, Groq (real langchain-groq against a local stub server) and typed error handling."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import groq
import httpx
import pytest

from edumind.config import Settings, load_dotenv
from edumind.rag import groq_provider
from edumind.rag.groq_provider import GroqProvider
from edumind.rag.providers import GeminiProvider, LLMError, create_llm_provider

REAL_SLEEP = time.sleep  # the fixtures replace time.sleep (a shared module attribute) with a no-op


class StubGroq:
    """Local HTTP server speaking Groq's OpenAI-compatible chat API; replies come from a script."""

    def __init__(self, script):
        self.script = list(script)
        self.requests: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
                status, payload, headers = outer.script.pop(0) if outer.script else (200, completion("{}"), {})
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


def completion(text, finish="stop"):
    return {
        "id": "x", "object": "chat.completion", "created": 0, "model": "openai/gpt-oss-120b",
        "choices": [{"index": 0, "finish_reason": finish, "message": {"role": "assistant", "content": text}}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7},
    }


def error(message, status, headers=None):
    return (status, {"error": {"message": message, "type": "x"}}, headers or {})


@pytest.fixture
def stub(monkeypatch):
    monkeypatch.setattr(groq_provider.time, "sleep", lambda _s: None)
    servers = []

    def make(script):
        server = StubGroq(script)
        servers.append(server)
        return server

    yield make
    for server in servers:
        server.close()


def provider(server, **options):
    return GroqProvider("openai/gpt-oss-120b", api_key="gsk_test_secret", base_url=server.url, **options)


# -- selection and configuration --------------------------------------------------------------------
def test_factory_selects_groq_and_gemini(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    assert isinstance(create_llm_provider("groq", "openai/gpt-oss-120b"), GroqProvider)
    assert isinstance(create_llm_provider("GROQ", "openai/gpt-oss-120b"), GroqProvider)
    assert isinstance(create_llm_provider("gemini", "gemini-3.5-flash"), GeminiProvider)
    with pytest.raises(ValueError, match="Supported providers: groq, gemini"):
        create_llm_provider("nope", "m")


def test_missing_key_is_a_clear_config_error(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(LLMError, match="GROQ_API_KEY") as caught:
        create_llm_provider("groq", "openai/gpt-oss-120b")
    assert caught.value.kind == "config"


def test_defaults_aliases_and_gemini_fallback(monkeypatch):
    for name in ("EDUMIND_LLM_PROVIDER", "EDUMIND_LLM_MODEL", "LLM_PROVIDER", "LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings.from_environment()
    assert (settings.llm_provider, settings.llm_model) == ("groq", "openai/gpt-oss-120b")
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    settings = Settings.from_environment()
    assert (settings.llm_provider, settings.llm_model) == ("gemini", "gemini-3.5-flash")
    monkeypatch.setenv("LLM_MODEL", "gemini-x")
    monkeypatch.setenv("EDUMIND_LLM_PROVIDER", "groq")  # EDUMIND_* wins over the plain alias
    settings = Settings.from_environment()
    assert (settings.llm_provider, settings.llm_model) == ("groq", "gemini-x")


def test_dotenv_reads_values_but_never_overrides(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# c\nGROQ_API_KEY=from_file\nLLM_MODEL='m1'\n", encoding="utf-8")
    monkeypatch.delenv("EDUMIND_NO_DOTENV", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "from_env")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    load_dotenv(env)
    import os
    assert os.environ["GROQ_API_KEY"] == "from_env" and os.environ["LLM_MODEL"] == "m1"
    monkeypatch.delenv("LLM_MODEL")


# -- real ChatGroq path ---------------------------------------------------------------------------
def test_groq_generate_json_mode_and_utf8(stub):
    accents = '{"answer": "La dérivée seconde étudie la concavité de $f$ — œuvre d’élève"}'
    server = stub([(200, completion(accents), {})])
    llm = provider(server)
    out = llm.generate("Return only JSON with this shape: {}")
    assert json.loads(out)["answer"].startswith("La dérivée seconde")
    sent = server.requests[0]
    assert sent["path"].endswith("/chat/completions") and sent["auth"] == "Bearer gsk_test_secret"
    assert sent["body"]["model"] == "openai/gpt-oss-120b"
    assert sent["body"]["response_format"] == {"type": "json_object"}
    assert sent["body"]["reasoning_effort"] == "low"
    assert llm.last_usage["total_tokens"] == 7


def test_groq_plain_prompt_has_no_json_mode(stub):
    server = stub([(200, completion("bonjour"), {})])
    assert provider(server).generate("Say hello") == "bonjour"
    assert "response_format" not in server.requests[0]["body"]


def test_non_gpt_oss_model_gets_no_reasoning_effort(stub):
    server = stub([(200, completion("{}"), {})])
    GroqProvider("llama-3.3-70b-versatile", api_key="k", base_url=server.url).generate("json please")
    assert server.requests[0]["body"].get("reasoning_effort") is None


# -- error handling ---------------------------------------------------------------------------------
def test_invalid_key_is_not_retried(stub):
    server = stub([error("Invalid API Key", 401)])
    with pytest.raises(LLMError) as caught:
        provider(server).generate("x")
    assert caught.value.kind == "auth" and "GROQ_API_KEY" in str(caught.value)
    assert "gsk_test_secret" not in str(caught.value)
    assert len(server.requests) == 1


def test_forbidden_is_auth(stub):
    server = stub([error("forbidden", 403)])
    with pytest.raises(LLMError) as caught:
        provider(server).generate("x")
    assert caught.value.kind == "auth" and len(server.requests) == 1


def test_daily_quota_is_never_retried(stub):
    msg = "Rate limit reached for model openai/gpt-oss-120b on tokens per day (TPD): Limit 200000"
    server = stub([error(msg, 429, {"retry-after": "3"}), (200, completion("{}"), {})])
    with pytest.raises(LLMError) as caught:
        provider(server).generate("x")
    assert caught.value.kind == "quota" and caught.value.status == 429
    assert len(server.requests) == 1


def test_per_minute_rate_limit_retries_once_after_retry_after(stub, monkeypatch):
    waits = []
    monkeypatch.setattr(groq_provider.time, "sleep", waits.append)
    msg = "Rate limit reached on tokens per minute (TPM): Limit 8000"
    server = stub([error(msg, 429, {"retry-after": "2"}), (200, completion('{"ok": true}'), {})])
    assert json.loads(provider(server).generate("json")) == {"ok": True}
    assert len(server.requests) == 2 and waits == [2.0]


def test_rate_limit_retries_are_bounded(stub):
    msg = "Rate limit reached on tokens per minute (TPM)"
    server = stub([error(msg, 429)] * 5)
    with pytest.raises(LLMError) as caught:
        provider(server, max_retries=2).generate("x")
    assert caught.value.kind == "rate_limit" and len(server.requests) == 3


def test_server_error_then_success(stub):
    server = stub([error("boom", 503), (200, completion("{}"), {})])
    assert provider(server).generate("json") == "{}"
    assert len(server.requests) == 2


def test_server_error_exhausts_retries(stub):
    server = stub([error("boom", 500)] * 5)
    with pytest.raises(LLMError) as caught:
        provider(server, max_retries=1).generate("x")
    assert caught.value.kind == "server" and len(server.requests) == 2


def test_model_unavailable_not_retried(stub):
    server = stub([error("The model `x` does not exist", 404)])
    with pytest.raises(LLMError) as caught:
        provider(server).generate("x")
    assert caught.value.kind == "model_unavailable" and len(server.requests) == 1


def test_bad_request_not_retried(stub):
    server = stub([error("bad json", 400)])
    with pytest.raises(LLMError) as caught:
        provider(server).generate("x")
    assert caught.value.kind == "bad_request" and len(server.requests) == 1


def test_empty_and_truncated_responses_are_errors(stub):
    server = stub([(200, completion(""), {}), (200, completion('{"answer": "cut', "length"), {})])
    llm = provider(server)
    with pytest.raises(LLMError) as empty:
        llm.generate("x")
    assert empty.value.kind == "invalid_response"
    with pytest.raises(LLMError) as cut:
        llm.generate("x")
    assert cut.value.kind == "incomplete_response"


def test_network_failure_is_typed_and_bounded(monkeypatch):
    monkeypatch.setattr(groq_provider.time, "sleep", lambda _s: None)
    llm = GroqProvider("m", api_key="k", base_url="http://127.0.0.1:9", max_retries=1, max_total_seconds=20)
    with pytest.raises(LLMError) as caught:
        llm.generate("x")
    assert caught.value.kind == "network" and "gsk" not in str(caught.value)


def test_timeout_is_typed(stub):
    server = stub([])

    llm = provider(server, max_retries=0, timeout=1, max_total_seconds=5)
    original = server.server.RequestHandlerClass.do_POST

    def slow(self):
        REAL_SLEEP(2.5)
        original(self)

    server.server.RequestHandlerClass.do_POST = slow
    with pytest.raises(LLMError) as caught:
        llm.generate("x")
    assert caught.value.kind == "timeout"


def test_translate_covers_sdk_exceptions():
    llm = GroqProvider("m", api_key="k", client=object())
    request = httpx.Request("POST", "http://x")

    def err(cls, status):
        return cls("m", response=httpx.Response(status, request=request), body=None)

    assert llm._translate(err(groq.PermissionDeniedError, 403)).kind == "auth"
    assert llm._translate(err(groq.InternalServerError, 502)).kind == "server"
    assert llm._translate(groq.APITimeoutError(request=request)).kind == "timeout"
    assert llm._translate(groq.APIConnectionError(request=request)).kind == "network"
    assert llm._translate(ValueError("weird")).kind == "server"


def test_missing_langchain_groq_fails_at_startup_with_the_install_command(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake(name, *args, **kwargs):
        if name in ("groq", "langchain_groq"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake)
    with pytest.raises(LLMError, match="pip install -r requirements.txt") as caught:
        GroqProvider("m", api_key="k")
    assert caught.value.kind == "config"

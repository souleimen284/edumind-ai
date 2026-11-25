"""CORS is opt-in: absent by default, enabled only for origins listed in EDUMIND_CORS_ORIGINS."""

from fastapi.testclient import TestClient

from edumind.api.app import create_app
from edumind.config import Settings
from edumind.graph.tutor_graph import TutorGraph
from tests.test_math_api import ApiLLM
from tests.test_math_quiz import MathRetriever

ORIGIN = "http://localhost:5173"


def make_client(tmp_path):
    tutor = TutorGraph(MathRetriever(), ApiLLM([]), tmp_path / "c.sqlite")
    settings = Settings(quiz_database_path=tmp_path / "l.sqlite")
    return TestClient(create_app(settings=settings, tutor=tutor)), tutor


def preflight(http, origin):
    return http.options("/conversations", headers={
        "Origin": origin, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type"})


def test_no_cors_headers_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("EDUMIND_CORS_ORIGINS", raising=False)
    http, tutor = make_client(tmp_path)
    try:
        assert "access-control-allow-origin" not in preflight(http, ORIGIN).headers
        assert "access-control-allow-origin" not in http.get("/openapi.json", headers={"Origin": ORIGIN}).headers
    finally:
        tutor.close()


def test_listed_origin_is_allowed_and_others_are_not(tmp_path, monkeypatch):
    monkeypatch.setenv("EDUMIND_CORS_ORIGINS", f"{ORIGIN}, http://127.0.0.1:5173")
    http, tutor = make_client(tmp_path)
    try:
        allowed = preflight(http, ORIGIN)
        assert allowed.status_code == 200
        assert allowed.headers["access-control-allow-origin"] == ORIGIN
        assert "access-control-allow-origin" not in preflight(http, "http://evil.example").headers
        assert http.get("/openapi.json", headers={"Origin": ORIGIN}).headers["access-control-allow-origin"] == ORIGIN
    finally:
        tutor.close()

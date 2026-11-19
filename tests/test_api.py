import json

from fastapi.testclient import TestClient

from edumind.api.app import create_app
from edumind.graph.tutor_graph import TutorGraph
from tests.test_tutor_graph import FakeLLM, FakeRetriever


def test_conversation_api_lifecycle(tmp_path):
    tutor = TutorGraph(FakeRetriever(), FakeLLM(), tmp_path / "conversation.sqlite")
    client = TestClient(create_app(tutor=tutor))

    created = client.post("/conversations", json={"course_id": "ml"})
    assert created.status_code == 200
    conversation_id = created.json()["conversation_id"]

    response = client.post(
        f"/conversations/{conversation_id}/messages",
        json={"course_id": "ml", "message": "Explain gradient descent"},
    )
    assert response.status_code == 200
    assert response.json()["sources"][0]["page_number"] == 8

    history = client.get(f"/conversations/{conversation_id}/history")
    assert history.status_code == 200
    assert len(history.json()["messages"]) == 2

    deleted = client.delete(f"/conversations/{conversation_id}")
    assert deleted.status_code == 204
    tutor.close()

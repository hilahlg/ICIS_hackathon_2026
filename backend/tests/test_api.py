"""API tests using PydanticAI's TestModel - no real LLM calls, no API key needed."""

from agent_backend.agent import agent
from agent_backend.main import app
from fastapi.testclient import TestClient
from pydantic_ai.models.test import TestModel

client = TestClient(app)


def test_requests_for_other_host_names_are_refused():
    # A website that points its own name at 127.0.0.1 (DNS rebinding) sends its own Host.
    assert client.get("/api/conversations", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/health", headers={"Host": "127.0.0.1:8000"}).status_code == 200


def test_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_chat_keeps_conversation():
    with agent.override(model=TestModel(custom_output_text="hello!")):
        first = client.post("/api/chat", json={"message": "hi"})
        assert first.status_code == 200
        body = first.json()
        assert body["reply"] == "hello!"

        second = client.post(
            "/api/chat",
            json={"message": "again", "conversation_id": body["conversation_id"]},
        )
        assert second.json()["conversation_id"] == body["conversation_id"]


def test_conversations_are_saved_and_listed():
    with agent.override(model=TestModel(custom_output_text="hello!")):
        conv_id = client.post("/api/chat", json={"message": "first   question"}).json()[
            "conversation_id"
        ]
        client.post("/api/chat", json={"message": "follow up", "conversation_id": conv_id})

    listed = client.get("/api/conversations").json()
    assert [c["conversation_id"] for c in listed] == [conv_id]
    assert listed[0]["title"] == "first question"

    detail = client.get(f"/api/conversations/{conv_id}").json()
    assert [(m["role"], m["content"]) for m in detail["messages"]] == [
        ("user", "first   question"),
        ("assistant", "hello!"),
        ("user", "follow up"),
        ("assistant", "hello!"),
    ]


def test_history_survives_a_restart():
    """The agent gets the saved history even though nothing is kept in memory."""
    from agent_backend import store

    with agent.override(model=TestModel(custom_output_text="hello!")):
        conv_id = client.post("/api/chat", json={"message": "remember me"}).json()[
            "conversation_id"
        ]
    saved = store.load_messages(conv_id)
    assert saved is not None and len(saved) >= 2

    seen_history = []

    def capture(messages, info):
        from pydantic_ai.messages import ModelResponse, TextPart

        seen_history.extend(messages)
        return ModelResponse(parts=[TextPart("ok")])

    from pydantic_ai.models.function import FunctionModel

    with agent.override(model=FunctionModel(capture)):
        client.post("/api/chat", json={"message": "and now?", "conversation_id": conv_id})
    assert len(seen_history) > len(saved)


def test_unknown_conversation_is_404():
    assert client.get("/api/conversations/nope").status_code == 404
    assert client.delete("/api/conversations/nope").status_code == 404


def test_delete_conversation():
    with agent.override(model=TestModel(custom_output_text="hello!")):
        conv_id = client.post("/api/chat", json={"message": "bye"}).json()["conversation_id"]
    assert client.delete(f"/api/conversations/{conv_id}").status_code == 204
    assert client.get("/api/conversations").json() == []


def test_app_starts_up():
    """Run the real startup (lifespan), as `uv run agent-backend` does. Catches library
    combinations that only break at startup (e.g. tracing instrumentation)."""
    with TestClient(app) as started:
        assert started.get("/health").status_code == 200

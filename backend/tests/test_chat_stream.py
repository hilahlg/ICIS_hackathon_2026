"""Streamed chat replies (POST /api/chat/stream) - fake streaming models only, no real LLM."""

import base64
import json

from agent_backend.agent import agent
from agent_backend.main import app
from fastapi.testclient import TestClient
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

client = TestClient(app)


def streaming_model(pieces=("Hello ", "there", "!"), tool_calls: int = 0, fail: bool = False):
    """Fake model that streams its reply in pieces; it may call the time tool first."""
    calls = []

    async def stream(messages, info):
        calls.append(messages)
        if fail:
            raise RuntimeError("provider is down")
        if len(calls) <= tool_calls:
            yield {0: DeltaToolCall("get_current_time", "{}")}
            return
        for piece in pieces:
            yield piece

    return FunctionModel(stream_function=stream), calls


def events(resp) -> list[dict]:
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in resp.text.splitlines() if line]


def test_reply_streams_in_pieces_and_is_saved():
    model, _ = streaming_model()
    with agent.override(model=model):
        got = events(client.post("/api/chat/stream", json={"message": "Hi"}))
    assert got[0]["type"] == "conversation"
    conv_id = got[0]["conversation_id"]
    assert [e["text"] for e in got if e["type"] == "text"] == ["Hello ", "there", "!"]
    assert got[-1] == {"type": "done", "reply": "Hello there!"}

    turns = client.get(f"/api/conversations/{conv_id}").json()["messages"]
    assert [(t["role"], t["content"]) for t in turns] == [
        ("user", "Hi"),
        ("assistant", "Hello there!"),
    ]


def test_stream_continues_a_conversation():
    model, calls = streaming_model()
    with agent.override(model=model):
        first = events(client.post("/api/chat/stream", json={"message": "One"}))
        conv_id = first[0]["conversation_id"]
        second = events(
            client.post("/api/chat/stream", json={"message": "Two", "conversation_id": conv_id})
        )
    assert second[0]["conversation_id"] == conv_id
    assert len(calls[-1]) > 1  # the model saw the earlier turn
    assert len(client.get("/api/conversations").json()) == 1


def test_tool_calls_show_up_in_the_stream():
    model, _ = streaming_model(pieces=("It is now.",), tool_calls=1)
    with agent.override(model=model):
        got = events(client.post("/api/chat/stream", json={"message": "Time?"}))
    assert {"type": "tool", "name": "get_current_time"} in got
    assert got[-1] == {"type": "done", "reply": "It is now."}


def test_model_error_ends_the_stream_and_saves_nothing():
    model, _ = streaming_model(fail=True)
    with agent.override(model=model):
        got = events(client.post("/api/chat/stream", json={"message": "Hi"}))
    assert got[-1]["type"] == "error"
    assert "provider is down" in got[-1]["message"]
    assert client.get("/api/conversations").json() == []


def test_problems_before_the_reply_are_http_errors(app_settings):
    url = "/api/chat/stream"
    assert client.post(url, json={"message": "x", "model": "openai:nope"}).status_code == 400
    exe = {"filename": "a.exe", "data": base64.b64encode(b"MZ").decode()}
    assert client.post(url, json={"message": "x", "attachments": [exe]}).status_code == 415
    assert client.post(url, json={"message": " "}).status_code == 422
    app_settings(AGENT_MODEL="openai-chatgpt:gpt-6.1-sol")
    assert client.post(url, json={"message": "x"}).status_code == 401

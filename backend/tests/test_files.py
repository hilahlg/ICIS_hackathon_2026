"""File upload tests - FunctionModel records what the model receives; no real LLM."""

import base64

from agent_backend.agent import agent
from agent_backend.main import app
from fastapi.testclient import TestClient
from pydantic_ai.messages import (
    BinaryContent,
    ModelRequest,
    ModelResponse,
    TextContent,
    TextPart,
    UserPromptPart,
)
from pydantic_ai.models.function import FunctionModel

client = TestClient(app)
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def last_user_content(messages):
    for msg in reversed(messages):
        if isinstance(msg, ModelRequest):
            for part in msg.parts:
                if isinstance(part, UserPromptPart):
                    return part.content
    raise AssertionError("no user prompt")


def chat_capturing(payload):
    seen = {}

    def model(messages, info):
        seen["content"] = last_user_content(messages)
        return ModelResponse(parts=[TextPart("got it")])

    with agent.override(model=FunctionModel(model)):
        resp = client.post("/api/chat", json=payload)
    return resp, seen.get("content")


def test_image_text_and_pdf_reach_the_model():
    resp, content = chat_capturing(
        {
            "message": "what are these?",
            "attachments": [
                {"filename": "cat.png", "media_type": "image/png", "data": b64(PNG)},
                {"filename": "notes.py", "data": b64(b"print('hi')")},
                {"filename": "doc.pdf", "media_type": "application/pdf", "data": b64(b"%PDF-1.4")},
            ],
        }
    )
    assert resp.status_code == 200
    text, image, code, pdf = content
    assert text == "what are these?"
    assert isinstance(image, BinaryContent) and image.is_image and image.identifier == "cat.png"
    assert isinstance(code, TextContent) and "print('hi')" in code.content
    assert '<file name="notes.py">' in code.content
    assert isinstance(pdf, BinaryContent) and pdf.is_document


def test_file_without_message_and_saved_with_attachment_names():
    resp, _ = chat_capturing(
        {"attachments": [{"filename": "a.txt", "media_type": "text/plain", "data": b64(b"x")}]}
    )
    conv_id = resp.json()["conversation_id"]

    listed = client.get("/api/conversations").json()
    assert listed[0]["title"] == "a.txt"
    turns = client.get(f"/api/conversations/{conv_id}").json()["messages"]
    assert turns[0] == {"role": "user", "content": "", "attachments": ["a.txt"]}
    assert turns[1]["content"] == "got it"


def test_unsupported_file_is_415():
    resp, _ = chat_capturing(
        {"message": "hi", "attachments": [{"filename": "a.exe", "data": b64(b"MZ")}]}
    )
    assert resp.status_code == 415
    assert "a.exe" in resp.json()["detail"]


def test_binary_file_pretending_to_be_text_is_415():
    resp, _ = chat_capturing(
        {"message": "hi", "attachments": [{"filename": "a.txt", "data": b64(b"\xff\xfe\x00")}]}
    )
    assert resp.status_code == 415


def test_empty_message_without_files_is_422():
    assert client.post("/api/chat", json={"message": "  "}).status_code == 422


def test_too_many_files_is_422():
    att = {"filename": "a.txt", "data": b64(b"x")}
    assert client.post("/api/chat", json={"attachments": [att] * 6}).status_code == 422

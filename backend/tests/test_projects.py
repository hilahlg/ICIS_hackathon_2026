"""The R&R flow: upload -> issues extracted and ranked -> author notes -> issue chats.
Fake models only (FunctionModel), no real LLM."""

import base64
import json

import pytest
from agent_backend.agents import coach, extractor, prioritizer, prompt
from agent_backend.main import app
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

client = TestClient(app)

PAPER = "Introduction\nWe study trust in AI.\nMethod\nWe surveyed 40 students."
AE_REPORT = "The sample of 40 students is too small and not representative."
R1_REPORT = "I like the topic. The sample is too small. Also, the framing is unclear."

EXTRACTION = {
    "sections": ["Introduction", "Method"],
    "issues": [
        {
            "title": "Sample size",
            "summary": "The sample is too small.",
            "section": "method",  # matched case-insensitively
            "severity": 4,
            "sources": [
                {
                    "report": "AE",
                    "passage": AE_REPORT,
                    "highlight": "too small",
                },
                {
                    "report": "Reviewer 1",
                    "passage": "The sample is too small. Also, the framing is unclear.",
                    "highlight": "The sample is too small.",
                },
            ],
            "paper_quote": "We surveyed 40 students.",
        },
        {
            "title": "Framing",
            "summary": "The framing is unclear.",
            "section": "Discussion",  # not a section -> Overarching
            "severity": 3,
            "sources": [
                {
                    "report": "Reviewer 1",
                    "passage": "The sample is too small. Also, the framing is unclear.",
                    "highlight": "the framing is unclear",
                },
                {"report": "Reviewer 1", "passage": "Made up text.", "highlight": "Made up"},
            ],
            "paper_quote": "Not in the paper.",
        },
    ],
}


def structured(output: dict | list) -> FunctionModel:
    """A fake model that returns `output` as the agent's structured output."""

    def answer(messages, info):
        args = output if isinstance(output, dict) else {"response": output}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

    return FunctionModel(answer)


def b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def upload(**extra) -> dict:
    body = {
        "title": "My paper",
        "paper": {"filename": "paper.txt", "data": b64(PAPER)},
        "reviews": [
            {"filename": "ae.txt", "data": b64(AE_REPORT), "role": "AE", "label": "AE"},
            {
                "filename": "r1.md",
                "data": b64(R1_REPORT),
                "role": "Reviewer",
                "label": "Reviewer 1",
            },
        ],
        **extra,
    }
    resp = client.post("/api/projects", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


VIEWS = [{"issue": 1, "view": "less", "note": "We already justify the sample."}]


@pytest.fixture
def fake_models():
    with (
        extractor.override(model=structured(EXTRACTION)),
        prioritizer.override(model=structured(VIEWS)),
    ):
        yield


def get(project_id: str) -> dict:
    return client.get(f"/api/projects/{project_id}").json()


def test_upload_extracts_and_ranks_issues(fake_models):
    project = get(upload()["id"])  # the background job has run by now
    assert project["status"] == "ready", project["error"]
    assert project["title"] == "My paper"
    assert project["sections"] == ["Introduction", "Method"]
    assert [r["label"] for r in project["reviews"]] == ["AE", "Reviewer 1"]
    assert "paper_text" not in project

    sample, framing = project["issues"]  # sorted by rank
    assert (sample["rank"], sample["section"]) == (1, "Method")
    # severity 4 x editor 1.5 + 0.5 for the second report
    assert sample["score"] == 6.5
    assert [s["role"] for s in sample["sources"]] == ["AE", "Reviewer"]
    assert all(s["verified"] for s in sample["sources"]) and sample["paper_quote_verified"]

    assert (framing["rank"], framing["section"]) == (2, "Overarching")
    assert [s["verified"] for s in framing["sources"]] == [True, False]
    assert framing["paper_quote_verified"] is False
    assert framing["author_view"] is None


def test_author_notes_change_the_ranking(fake_models):
    project_id = upload()["id"]
    resp = client.put(f"/api/projects/{project_id}/notes", json={"notes": "Sample is fine."})
    assert resp.status_code == 200
    project = get(project_id)
    assert project["status"] == "ready"
    assert project["notes"] == "Sample is fine."
    sample = next(i for i in project["issues"] if i["title"] == "Sample size")
    assert sample["author_view"] == "less"
    assert sample["author_note"] == "We already justify the sample."
    assert sample["score"] == round(4 * 1.5 * 0.7 + 0.5, 2)


def test_agents_use_the_markdown_prompts():
    seen = []

    def answer(messages, info):
        seen.append(info.instructions)
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, EXTRACTION)])

    with extractor.override(model=FunctionModel(answer)):
        upload()
    assert seen[0] == prompt("extractor")
    assert "Overarching" in seen[0]  # agents.OVERARCHING, used by the code


def test_extraction_errors_are_shown():
    def fail(messages, info):
        raise RuntimeError("model is down")

    with extractor.override(model=FunctionModel(fail)):
        project = get(upload()["id"])
    assert project["status"] == "error"
    assert "model is down" in project["error"]


def test_bad_uploads_are_http_errors():
    paper = {"filename": "paper.txt", "data": b64(PAPER)}
    review = {"filename": "r.txt", "data": b64("ok"), "role": "Reviewer", "label": "R1"}
    url = "/api/projects"
    bad_file = {**review, "filename": "r.exe"}
    assert client.post(url, json={"paper": paper, "reviews": [bad_file]}).status_code == 415
    assert client.post(url, json={"paper": paper, "reviews": []}).status_code == 422
    assert client.post(url, json={"paper": paper, "reviews": [review, review]}).status_code == 422
    assert (
        client.post(url, json={"paper": paper, "reviews": [review], "model": "x:y"}).status_code
        == 400
    )
    assert client.get("/api/projects").json() == []


def test_projects_are_listed_and_deleted(fake_models):
    project_id = upload()["id"]
    assert [p["id"] for p in client.get("/api/projects").json()] == [project_id]
    assert client.delete(f"/api/projects/{project_id}").status_code == 204
    assert client.get(f"/api/projects/{project_id}").status_code == 404
    assert client.delete(f"/api/projects/{project_id}").status_code == 404


# --- Issue chats ---------------------------------------------------------------------------


def coach_model(reply="Did you read the AE correctly?"):
    seen = []

    async def stream(messages, info):
        seen.append((messages, info.instructions))
        for word in reply.split(" "):
            yield word + " "

    return FunctionModel(stream_function=stream), seen


def chat(project_id, issue_id, message):
    resp = client.post(
        f"/api/projects/{project_id}/issues/{issue_id}/chat/stream", json={"message": message}
    )
    assert resp.status_code == 200, resp.text
    return [json.loads(line) for line in resp.text.splitlines() if line]


def test_issue_chat_starts_empty_and_is_saved(fake_models):
    project_id = upload()["id"]
    url = f"/api/projects/{project_id}/issues/1/chat"
    assert client.get(url).json() == []  # the author speaks first
    assert get(project_id)["issues"][0]["chat_started"] is False

    model, seen = coach_model()
    with coach.override(model=model):
        events = chat(project_id, 1, "I think they want more data.")
        chat(project_id, 1, "Why?")
    assert events[-1] == {"type": "done", "reply": "Did you read the AE correctly? "}
    assert [t["role"] for t in client.get(url).json()] == ["user", "assistant"] * 2
    assert get(project_id)["issues"][0]["chat_started"] is True

    # The coach sees the issue, its verbatim quotes and the paper; and the earlier turns.
    instructions = seen[0][1]
    assert instructions.startswith(prompt("coach"))
    assert "Sample size" in instructions and '"too small"' in instructions
    assert "We surveyed 40 students." in instructions
    assert len(seen[1][0]) > len(seen[0][0])


def test_issue_chat_errors(fake_models):
    project_id = upload()["id"]
    base = f"/api/projects/{project_id}/issues"
    assert client.post(f"{base}/99/chat/stream", json={"message": "x"}).status_code == 404
    assert client.post(f"{base}/1/chat/stream", json={"message": ""}).status_code == 422

    def fail(messages, info):
        raise RuntimeError("provider is down")

    with coach.override(model=FunctionModel(fail)):
        events = chat(project_id, 1, "hi")
    assert events[-1]["type"] == "error"
    assert client.get(f"{base}/1/chat").json() == []  # nothing saved

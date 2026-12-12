"""The R&R flow: upload -> issues extracted (with progress) -> focus / resolve -> issue chats.
Fake models only (FunctionModel), no real LLM."""

import base64
import json

import pytest
from agent_backend.agents import coach, extractor, prompt
from agent_backend.main import app
from fastapi.testclient import TestClient
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

client = TestClient(app)

PAPER = "Introduction\nWe study trust in AI.\nMethod\nWe surveyed 40 students."
AE_REPORT = "The sample of 40 students is too small and not representative."
R1_PARAGRAPH_2 = "The sample is too small. Also, the framing is\nunclear."
R1_REPORT = f"I like the topic.\n\n{R1_PARAGRAPH_2}"

EXTRACTION = {
    "sections": ["Introduction", "Method"],
    "issues": [
        {
            "title": "Sample size",
            "summary": "The sample is too small.",
            "section": "method",  # matched case-insensitively
            "severity": 4,
            "sources": [
                {"report": "AE", "paragraph": 1, "highlight": "too small"},
                {"report": "Reviewer 1", "paragraph": 2, "highlight": "The sample is too small."},
            ],
        },
        {
            "title": "Framing",
            "summary": "The framing is unclear.",
            "section": "Discussion",  # not a section -> Overarching
            "severity": 3,
            "sources": [
                # wrong paragraph number: the one that has the words is used
                {"report": "Reviewer 1", "paragraph": 1, "highlight": "the framing is unclear"},
                {"report": "Reviewer 1", "paragraph": 9, "highlight": "Made up"},
            ],
        },
    ],
}


def structured(output: dict) -> FunctionModel:
    """A fake model that streams `output` as the agent's structured output, in pieces."""

    async def stream(messages, info):
        args = json.dumps(output)
        name = info.output_tools[0].name
        yield {0: DeltaToolCall(name=name, json_args=args[: len(args) // 2])}
        yield {0: DeltaToolCall(json_args=args[len(args) // 2 :])}

    return FunctionModel(stream_function=stream)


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


@pytest.fixture
def fake_models():
    with extractor.override(model=structured(EXTRACTION)):
        yield


def get(project_id: str) -> dict:
    return client.get(f"/api/projects/{project_id}").json()


def test_upload_extracts_issues_with_whole_paragraphs(fake_models):
    created = upload()
    assert created["status"] == "extracting"
    assert created["progress"]["stage"] == 1 and created["progress"]["estimate_seconds"] > 0

    project = get(created["id"])  # the background job has run by now
    assert project["status"] == "ready", project["error"]
    assert project["title"] == "My paper"
    assert project["sections"] == ["Introduction", "Method"]
    assert [r["label"] for r in project["reviews"]] == ["AE", "Reviewer 1"]
    assert "paper_text" not in project
    assert project["progress"]["stage"] == 3 and project["progress"]["issues_found"] == 2
    assert project["progress"]["seconds"] is not None

    sample, framing = project["issues"]
    assert (sample["id"], sample["section"], sample["resolved"]) == (1, "Method", False)
    assert [(s["role"], s["paragraph"]) for s in sample["sources"]] == [
        ("AE", 1),
        ("Reviewer", 2),
    ]
    # the whole paragraph, not just the highlighted words (wrapped lines joined)
    assert (
        sample["sources"][1]["passage"] == "The sample is too small. Also, the framing is unclear."
    )
    assert all(s["verified"] for s in sample["sources"])

    assert (framing["id"], framing["section"]) == (2, "Overarching")
    assert [(s["paragraph"], s["verified"]) for s in framing["sources"]] == [
        (2, True),
        (None, False),
    ]


def test_shared_paragraphs_link_their_issues(fake_models):
    project_id = upload()["id"]
    sample, framing = get(project_id)["issues"]
    # Reviewer 1's paragraph 2 feeds both issues; the AE paragraph only the first
    assert [s["also_in"] for s in sample["sources"]] == [[], [2]]
    # the unfound highlight has no paragraph, so it links to nothing
    assert [s["also_in"] for s in framing["sources"]] == [[1], []]
    # the PATCH answer carries the links too
    patched = client.patch(f"/api/projects/{project_id}/issues/2", json={"focus": True}).json()
    assert patched["sources"][0]["also_in"] == [1]


def test_time_estimate_learns_from_earlier_projects(monkeypatch):
    from agent_backend import projects, store

    project = {"reviews": [{"text": "x" * 4000}], "paper_text": "y" * 4000}
    rough = projects.new_progress(project)["estimate_seconds"]  # no earlier projects yet
    assert rough == 20 + 4000 / 400 + 4000 / 4000
    # earlier projects took twice as long as roughly estimated
    monkeypatch.setattr(store, "recent_progress", lambda: [{"rough_seconds": 10, "seconds": 20}])
    assert projects.new_progress(project)["estimate_seconds"] == 2 * rough


def test_issues_can_be_tackled_first_and_resolved(fake_models):
    project_id = upload()["id"]
    url = f"/api/projects/{project_id}/issues/2"
    focused = client.patch(url, json={"focus": True}).json()
    assert focused["focused_at"] and focused["resolved"] is False
    assert client.patch(url, json={"focus": True}).json()["focused_at"] == focused["focused_at"]

    resolved = client.patch(url, json={"resolved": True}).json()
    assert resolved["resolved"] is True and resolved["focused_at"] == focused["focused_at"]
    assert client.patch(url, json={"focus": False}).json()["focused_at"] is None

    issue = get(project_id)["issues"][1]
    assert (issue["resolved"], issue["focused_at"]) == (True, None)
    assert client.patch(f"/api/projects/{project_id}/issues/99", json={}).status_code == 404


def test_notes_are_saved(fake_models):
    project_id = upload()["id"]
    resp = client.put(f"/api/projects/{project_id}/notes", json={"notes": "Sample is fine."})
    assert resp.status_code == 200
    assert get(project_id)["notes"] == "Sample is fine."
    # the thoughts are required: empty or blank is refused and nothing changes
    for blank in ["", "   \n "]:
        resp = client.put(f"/api/projects/{project_id}/notes", json={"notes": blank})
        assert resp.status_code == 422
    assert get(project_id)["notes"] == "Sample is fine."


def test_agents_use_the_markdown_prompts():
    seen = []
    model = structured(EXTRACTION)
    real = model.stream_function

    async def spy(messages, info):
        seen.append(info.instructions)
        async for piece in real(messages, info):
            yield piece

    model.stream_function = spy
    with extractor.override(model=model):
        upload()
    assert seen[0] == prompt("extractor")
    assert "Overarching" in seen[0]  # agents.OVERARCHING, used by the code


def test_reports_are_sent_as_numbered_paragraphs(fake_models):
    from agent_backend import projects, store

    project = store.get_project(upload()["id"])
    text = projects._extraction_prompt(project)
    assert f"[P2] {R1_PARAGRAPH_2.replace(chr(10), ' ')}" in text


def test_extraction_errors_are_shown():
    async def fail(messages, info):
        raise RuntimeError("model is down")
        yield  # a generator

    with extractor.override(model=FunctionModel(stream_function=fail)):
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
    assert "too small. Also, the framing is unclear" in instructions  # whole paragraph
    assert "We surveyed 40 students." in instructions  # the paper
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

"""HTTP API. This is the only contract the frontend depends on.

Changing these request/response models is an API change: update web/ and the README "API"
section in the same change.
"""

import json
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from pydantic_ai import AgentRunResultEvent
from pydantic_ai.messages import PartDeltaEvent, PartStartEvent, TextPart, TextPartDelta

from agent_backend import documents, models, projects, store
from agent_backend.agents import IssueContext, coach
from agent_backend.models import NotSignedInError, UnknownModelError, get_model, uses_oauth

logger = logging.getLogger(__name__)
router = APIRouter()


# --- Models (request/response bodies) ------------------------------------------------------


class UploadedFile(BaseModel):
    filename: str = Field(min_length=1)
    data: str  # file bytes, base64-encoded


class ReviewUpload(UploadedFile):
    role: Literal["AE", "SE", "Reviewer"]
    label: str = Field(min_length=1)  # e.g. "Reviewer 1", "AE"; unique per project


class ProjectCreate(BaseModel):
    title: str = ""
    model: str | None = None  # one of GET /api/models; empty: the default
    paper: UploadedFile
    reviews: list[ReviewUpload] = Field(min_length=1, max_length=documents.MAX_REVIEWS)


class NotesUpdate(BaseModel):
    # Required: the author gives their view on the reviews before working on the issues.
    notes: str = Field(min_length=1, pattern=r"\S")


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    model: str | None = None  # empty: the project's model


class IssueUpdate(BaseModel):
    focus: bool | None = None  # tackle first; None: leave as it is
    resolved: bool | None = None


class ProjectSummary(BaseModel):
    id: str
    title: str
    status: str  # "extracting" | "ready" | "error"
    created_at: str


class Source(BaseModel):
    report: str  # review label, e.g. "Reviewer 1"
    role: str  # "AE" | "SE" | "Reviewer"
    paragraph: int | None = None  # number of the paragraph in the report (1 = first)
    passage: str  # the whole paragraph of the report
    highlight: str  # the words of the paragraph that belong to this issue
    verified: bool  # highlight found word for word in the paragraph
    also_in: list[int] = []  # ids of the other issues that quote the same paragraph


class Issue(BaseModel):
    id: int  # stable: "Issue 7" stays issue 7
    title: str
    summary: str
    section: str  # one of the project's sections, or "Overarching"
    severity: int  # 1-5
    sources: list[Source]
    resolved: bool = False
    focused_at: str | None = None  # set when marked "tackle first"; None if not
    chat_started: bool = False


class Progress(BaseModel):
    """While status is "extracting"; kept afterwards (seconds = how long it took)."""

    stage: int = 0  # 1-3
    stage_label: str = ""
    stages: int = 3
    stage_labels: list[str] = []  # the name of each stage
    started_at: str | None = None
    estimate_seconds: int = 0  # predicted total duration
    issues_found: int = 0  # so far
    seconds: int | None = None  # actual duration, once ready


class ReviewInfo(BaseModel):
    label: str
    role: str
    filename: str


class ProjectDetail(ProjectSummary):
    error: str
    model: str
    paper_name: str
    reviews: list[ReviewInfo]
    notes: str
    sections: list[str]  # tabs; "Overarching" comes in addition
    issues: list[Issue]
    progress: Progress


class ChatTurn(BaseModel):
    role: str  # "user" | "assistant"
    content: str


class ModelOption(BaseModel):
    id: str  # what to send back as `model`, e.g. "openai-chatgpt:gpt-6.1-sol"
    label: str  # for display, e.g. "gpt-6.1-sol · ChatGPT plan"


class ModelList(BaseModel):
    default: str
    models: list[ModelOption]


# --- Status + models -----------------------------------------------------------------------


@router.get("/health")
async def health() -> dict[str, str]:
    return {
        "status": "ok",
        "model": models.default_model(),
        "auth": "openai-oauth" if uses_oauth() else "api-key",
    }


@router.get("/api/models", response_model=ModelList)
async def list_models() -> ModelList:
    """The models the user can choose (AVAILABLE_MODELS; AGENT_MODEL first)."""
    return ModelList(
        default=models.default_model(),
        models=[ModelOption(id=m, label=models.label(m)) for m in models.available_models()],
    )


def _model(name: str | None = None):
    """The model to run (`name` or the default), or the HTTP error to show the user."""
    try:
        return get_model(name)
    except UnknownModelError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NotSignedInError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


# --- Projects ------------------------------------------------------------------------------


def _project(project_id: str) -> dict:
    project = store.get_project(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def _issues(project: dict) -> list[Issue]:
    chats = store.chat_ids(project["id"])
    return [
        Issue(**i, chat_started=f"{project['id']}:{i['id']}" in chats)
        for i in projects.link_shared_paragraphs(project["issues"])
    ]


def _detail(project: dict) -> ProjectDetail:
    issues = _issues(project)
    return ProjectDetail(
        **{k: v for k, v in project.items() if k not in {"issues", "paper_text"}}, issues=issues
    )


def _text(file: UploadedFile) -> str:
    try:
        return documents.extract_text(file.filename, file.data)
    except documents.UnsupportedFileError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc


@router.get("/api/projects", response_model=list[ProjectSummary])
async def list_projects() -> list[ProjectSummary]:
    """Projects, newest first."""
    return [ProjectSummary(**p) for p in store.list_projects()]


@router.post("/api/projects", response_model=ProjectDetail, status_code=201)
async def create_project(req: ProjectCreate, background: BackgroundTasks) -> ProjectDetail:
    """Upload a paper and its review reports. The agent integrates them into issues in the
    background (status "extracting" -> "ready", see `progress`); poll GET /api/projects/{id}."""
    labels = [r.label.strip() for r in req.reviews]
    if len(set(labels)) != len(labels):
        raise HTTPException(status_code=422, detail="Each review needs its own label")
    _model(req.model)  # unknown model / not signed in: fail now, not in the background
    project = {
        "id": str(uuid.uuid4()),
        "title": req.title.strip() or req.paper.filename,
        "status": "extracting",
        "model": models.resolve(req.model),
        "paper_name": req.paper.filename,
        "paper_text": _text(req.paper),
        "reviews": [
            {"label": label, "role": r.role, "filename": r.filename, "text": _text(r)}
            for label, r in zip(labels, req.reviews, strict=True)
        ],
    }
    store.create_project(**project, progress=projects.new_progress(project))
    project_id = project["id"]
    logger.info("project %s created with %d reviews", project_id, len(req.reviews))
    background.add_task(projects.process, project_id)
    return _detail(_project(project_id))


@router.get("/api/projects/{project_id}", response_model=ProjectDetail)
async def get_project(project_id: str) -> ProjectDetail:
    return _detail(_project(project_id))


@router.put("/api/projects/{project_id}/notes", response_model=ProjectDetail)
async def update_notes(project_id: str, req: NotesUpdate) -> ProjectDetail:
    """The author's thoughts on the reviews (the issue chats take them into account)."""
    _project(project_id)
    store.update_project(project_id, notes=req.notes)
    return _detail(_project(project_id))


@router.patch("/api/projects/{project_id}/issues/{issue_id}", response_model=Issue)
async def update_issue(project_id: str, issue_id: int, req: IssueUpdate) -> Issue:
    """Mark an issue to tackle first (`focus`) and/or as resolved."""
    _project(project_id)
    if projects.update_issue(project_id, issue_id, focus=req.focus, resolved=req.resolved) is None:
        raise HTTPException(status_code=404, detail="Issue not found")
    return next(i for i in _issues(_project(project_id)) if i.id == issue_id)


@router.delete("/api/projects/{project_id}", status_code=204)
async def delete_project(project_id: str) -> Response:
    if not store.delete_project(project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    return Response(status_code=204)


# --- Issue chats ---------------------------------------------------------------------------


def _issue(project: dict, issue_id: int) -> dict:
    for issue in project["issues"]:
        if issue["id"] == issue_id:
            return issue
    raise HTTPException(status_code=404, detail="Issue not found")


@router.get("/api/projects/{project_id}/issues/{issue_id}/chat", response_model=list[ChatTurn])
async def get_chat(project_id: str, issue_id: int) -> list[ChatTurn]:
    """The issue's chat so far (empty at the start: the author speaks first)."""
    _issue(_project(project_id), issue_id)
    return [
        ChatTurn(**t) for t in store.to_display(store.load_messages(f"{project_id}:{issue_id}"))
    ]


@router.post("/api/projects/{project_id}/issues/{issue_id}/chat/stream")
async def chat_stream(project_id: str, issue_id: int, req: ChatRequest) -> StreamingResponse:
    """One turn of the issue's chat, streamed as one JSON event per line (application/x-ndjson):
    {"type": "text", "text": "..."}   - the next piece of the reply
    {"type": "done", "reply": "..."}  - finished; the chat is saved
    {"type": "error", "message": "..."} - stopped; nothing is saved
    Problems found before the reply starts (unknown issue/model, not signed in) are HTTP errors."""
    project = _project(project_id)
    deps = IssueContext(
        issue=_issue(project, issue_id),
        author_notes=project["notes"],
        paper_text=project["paper_text"],
    )
    model = _model(req.model or project["model"])
    conversation_id = f"{project_id}:{issue_id}"
    history = store.load_messages(conversation_id)

    async def lines() -> AsyncIterator[str]:
        async for event in _stream(conversation_id, history, req.message, deps, model):
            yield json.dumps(event) + "\n"

    return StreamingResponse(
        lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-cache"}
    )


async def _stream(conversation_id, history, message, deps, model) -> AsyncIterator[dict]:
    wrote_text = False
    try:
        async with coach.run_stream_events(
            message, message_history=history, deps=deps, model=model
        ) as events:
            async for event in events:
                text = None
                if isinstance(event, PartStartEvent) and isinstance(event.part, TextPart):
                    text = ("\n\n" if wrote_text else "") + event.part.content
                elif isinstance(event, PartDeltaEvent) and isinstance(event.delta, TextPartDelta):
                    text = event.delta.content_delta
                elif isinstance(event, AgentRunResultEvent):
                    store.save_messages(conversation_id, event.result.all_messages())
                    yield {"type": "done", "reply": event.result.output}
                if text:
                    wrote_text = True
                    yield {"type": "text", "text": text}
    except Exception as exc:  # the stream has started: report the error in it, not as HTTP
        logger.exception("chat stream failed")
        yield {"type": "error", "message": f"The agent could not answer: {exc}"}

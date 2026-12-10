"""HTTP API. This is the only contract the frontend depends on.

Add new endpoints here (or in a new router module included in main.py), with pydantic
request/response models. Changing these models is an API change: update web/ in the same change.
"""

import json
import logging
import uuid
from collections.abc import AsyncIterator

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator
from pydantic_ai import AgentRunResultEvent
from pydantic_ai.messages import (
    FunctionToolCallEvent,
    ModelMessage,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    UserContent,
)

from agent_backend import files, models, store
from agent_backend.agent import agent
from agent_backend.models import NotSignedInError, UnknownModelError, get_model, uses_oauth

logger = logging.getLogger(__name__)
router = APIRouter()


# --- Models (request/response bodies) ------------------------------------------------------


class Attachment(BaseModel):
    filename: str = Field(min_length=1)
    media_type: str | None = None  # guessed from the filename when missing
    data: str  # file bytes, base64-encoded


class ChatRequest(BaseModel):
    message: str = ""
    conversation_id: str | None = None  # empty: start a new conversation
    model: str | None = None  # one of GET /api/models; empty: the default (AGENT_MODEL)
    attachments: list[Attachment] = Field(default_factory=list, max_length=files.MAX_FILES)

    @model_validator(mode="after")
    def _not_empty(self) -> "ChatRequest":
        if not self.message.strip() and not self.attachments:
            raise ValueError("Send a message, a file, or both")
        return self


class ChatResponse(BaseModel):
    conversation_id: str
    reply: str


class ConversationSummary(BaseModel):
    conversation_id: str
    title: str
    created_at: str
    updated_at: str


class ChatTurn(BaseModel):
    role: str  # "user" | "assistant"
    content: str
    attachments: list[str] = []  # filenames of files sent with this message


class ConversationDetail(ConversationSummary):
    messages: list[ChatTurn]


class ModelOption(BaseModel):
    id: str  # what to send back as `model`, e.g. "openai-chatgpt:gpt-6.1-sol"
    label: str  # for display, e.g. "gpt-6.1-sol · ChatGPT plan"


class ModelList(BaseModel):
    default: str
    models: list[ModelOption]


def _summary(info: store.ConversationInfo) -> ConversationSummary:
    return ConversationSummary(
        conversation_id=info.id,
        title=info.title,
        created_at=info.created_at,
        updated_at=info.updated_at,
    )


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
    """The models the user can choose for a chat (AVAILABLE_MODELS; AGENT_MODEL first)."""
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


# --- Chat ----------------------------------------------------------------------------------


def _build_prompt(req: ChatRequest) -> str | list[UserContent]:
    """Plain text, or the text followed by the attached files (HTTP 415 for unsupported ones)."""
    if not req.attachments:
        return req.message
    content: list[UserContent] = [req.message] if req.message.strip() else []
    try:
        for att in req.attachments:
            content.append(files.to_prompt_content(att.filename, att.media_type, att.data))
    except files.UnsupportedFileError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    logger.info("chat attachments=%s", [a.filename for a in req.attachments])
    return content


def _title(req: ChatRequest) -> str:
    return req.message.strip() or ", ".join(a.filename for a in req.attachments)


def _prepare(req: ChatRequest) -> tuple[str, list[ModelMessage], str | list[UserContent], object]:
    """Everything a chat turn needs; raises HTTP errors before any model call."""
    conversation_id = req.conversation_id or str(uuid.uuid4())
    history = store.load_messages(conversation_id) or []
    prompt = _build_prompt(req)
    model = _model(req.model)
    logger.info("chat conversation=%s history_len=%d", conversation_id, len(history))
    return conversation_id, history, prompt, model


@router.post("/api/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    """One chat turn; the whole reply at once. See /api/chat/stream for the streamed version."""
    conversation_id, history, prompt, model = _prepare(req)
    result = await agent.run(prompt, message_history=history, model=model)
    store.save_messages(conversation_id, result.all_messages(), first_prompt=_title(req))
    return ChatResponse(conversation_id=conversation_id, reply=result.output)


@router.post("/api/chat/stream")
async def chat_stream(req: ChatRequest) -> StreamingResponse:
    """Like POST /api/chat, but streams the reply as it is written: one JSON event per line
    (application/x-ndjson). Problems found before the reply starts (unknown model, not signed in,
    unsupported file) are HTTP errors; problems after that arrive as an "error" event."""
    conversation_id, history, prompt, model = _prepare(req)

    async def lines() -> AsyncIterator[str]:
        async for event in _stream_events(conversation_id, history, prompt, model, _title(req)):
            yield json.dumps(event) + "\n"

    return StreamingResponse(
        lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-cache"}
    )


async def _stream_events(
    conversation_id: str,
    history: list[ModelMessage],
    prompt: str | list[UserContent],
    model,
    title: str,
) -> AsyncIterator[dict]:
    """One chat turn as events:
    {"type": "conversation", "conversation_id": "..."}  - first; the id to send next time
    {"type": "text", "text": "..."}                     - the next piece of the reply
    {"type": "tool", "name": "..."}                     - the agent calls a tool
    {"type": "done", "reply": "..."}                    - finished; the conversation is saved
    {"type": "error", "message": "..."}                 - stopped; nothing is saved
    """
    yield {"type": "conversation", "conversation_id": conversation_id}
    wrote_text = False
    try:
        async with agent.run_stream_events(prompt, message_history=history, model=model) as events:
            async for event in events:
                text = None
                if isinstance(event, PartStartEvent) and isinstance(event.part, TextPart):
                    # A new text part (e.g. after a tool call): keep it apart from earlier text.
                    text = ("\n\n" if wrote_text else "") + event.part.content
                elif isinstance(event, PartDeltaEvent) and isinstance(event.delta, TextPartDelta):
                    text = event.delta.content_delta
                elif isinstance(event, FunctionToolCallEvent):
                    yield {"type": "tool", "name": event.part.tool_name}
                elif isinstance(event, AgentRunResultEvent):
                    result = event.result
                    store.save_messages(conversation_id, result.all_messages(), first_prompt=title)
                    yield {"type": "done", "reply": result.output}
                if text:
                    wrote_text = True
                    yield {"type": "text", "text": text}
    except Exception as exc:  # the stream has started: report the error in it, not as HTTP
        logger.exception("chat stream failed")
        yield {"type": "error", "message": f"The agent could not answer: {exc}"}


# --- Conversations -------------------------------------------------------------------------


@router.get("/api/conversations", response_model=list[ConversationSummary])
async def list_conversations() -> list[ConversationSummary]:
    """Saved conversations, most recently updated first."""
    return [_summary(info) for info in store.list_conversations()]


@router.get("/api/conversations/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(conversation_id: str) -> ConversationDetail:
    """A saved conversation's user/assistant turns, to show it again or continue it."""
    info = store.get_info(conversation_id)
    messages = store.load_messages(conversation_id)
    if info is None or messages is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    turns = [ChatTurn(**turn) for turn in store.to_display(messages)]
    return ConversationDetail(**_summary(info).model_dump(), messages=turns)


@router.delete("/api/conversations/{conversation_id}", status_code=204)
async def delete_conversation(conversation_id: str) -> Response:
    if not store.delete_conversation(conversation_id):
        raise HTTPException(status_code=404, detail="Conversation not found")
    return Response(status_code=204)

"""Conversation storage: a local SQLite file, so chats survive backend restarts.

Each row holds a conversation's full PydanticAI message history (as JSON), which is what the
agent needs to continue it. The display helpers turn that history into plain user/assistant
turns for the frontend.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic_ai.messages import (
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    TextPart,
    UserPromptPart,
)

from agent_backend.config import get_settings
from agent_backend.files import attachment_name

TITLE_LENGTH = 60

_SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id         TEXT PRIMARY KEY,
    title      TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    messages   TEXT NOT NULL
)
"""


@dataclass
class ConversationInfo:
    id: str
    title: str
    created_at: str
    updated_at: str


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    path = get_settings().conversations_db
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute(_SCHEMA)
        with conn:  # commits on success, rolls back on error
            yield conn
    finally:
        conn.close()


def load_messages(conversation_id: str) -> list[ModelMessage] | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT messages FROM conversations WHERE id = ?", (conversation_id,)
        ).fetchone()
    return None if row is None else ModelMessagesTypeAdapter.validate_json(row[0])


def save_messages(conversation_id: str, messages: list[ModelMessage], first_prompt: str) -> None:
    now = datetime.now(UTC).isoformat()
    title = " ".join(first_prompt.split())[:TITLE_LENGTH]
    data = ModelMessagesTypeAdapter.dump_json(messages).decode()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO conversations (id, title, created_at, updated_at, messages)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET messages = excluded.messages,
                                          updated_at = excluded.updated_at
            """,
            (conversation_id, title, now, now, data),
        )


def get_info(conversation_id: str) -> ConversationInfo | None:
    with _connect() as conn:
        row = conn.execute(
            "SELECT id, title, created_at, updated_at FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
    return None if row is None else ConversationInfo(*row)


def list_conversations(limit: int = 50) -> list[ConversationInfo]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, title, created_at, updated_at FROM conversations "
            "ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [ConversationInfo(*row) for row in rows]


def delete_conversation(conversation_id: str) -> bool:
    with _connect() as conn:
        cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
    return cur.rowcount > 0


def to_display(messages: list[ModelMessage]) -> list[dict]:
    """User prompts (with attached filenames) and assistant text replies, in order.

    Tool calls/results are left out.
    """
    turns: list[dict] = []
    for msg in messages:
        if isinstance(msg, ModelRequest):
            for part in msg.parts:
                if not isinstance(part, UserPromptPart):
                    continue
                if isinstance(part.content, str):
                    turns.append({"role": "user", "content": part.content})
                    continue
                text, names = [], []
                for item in part.content:
                    if (name := attachment_name(item)) is not None:
                        names.append(name)
                    elif isinstance(item, str):
                        text.append(item)
                turns.append({"role": "user", "content": "\n".join(text), "attachments": names})
        elif isinstance(msg, ModelResponse):
            text = "".join(p.content for p in msg.parts if isinstance(p, TextPart))
            if text:
                turns.append({"role": "assistant", "content": text})
    return turns

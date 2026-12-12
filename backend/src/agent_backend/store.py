"""Storage: one local SQLite file, so projects and chats survive backend restarts.

* projects      - one R&R project: paper text, review reports, author notes, extracted issues.
                  Lists/dicts are stored as JSON.
* conversations - each issue's chat: the full PydanticAI message history (JSON), keyed by
                  "<project id>:<issue id>".
"""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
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

_SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id         TEXT PRIMARY KEY,
    title      TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    messages   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS projects (
    id         TEXT PRIMARY KEY,
    title      TEXT NOT NULL,
    status     TEXT NOT NULL,
    error      TEXT NOT NULL DEFAULT '',
    model      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    paper_name TEXT NOT NULL,
    paper_text TEXT NOT NULL,
    reviews    TEXT NOT NULL,
    notes      TEXT NOT NULL DEFAULT '',
    sections   TEXT NOT NULL DEFAULT '[]',
    issues     TEXT NOT NULL DEFAULT '[]',
    progress   TEXT NOT NULL DEFAULT '{}'
);
"""
# Columns added after the first version: added to existing databases on connect.
_ADDED_COLUMNS = {"progress": "TEXT NOT NULL DEFAULT '{}'"}
_JSON_FIELDS = {"reviews", "sections", "issues", "progress"}


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    path = get_settings().conversations_db
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(_SCHEMA)
        have = {row[1] for row in conn.execute("PRAGMA table_info(projects)")}
        for name, kind in _ADDED_COLUMNS.items():
            if name not in have:
                conn.execute(f"ALTER TABLE projects ADD COLUMN {name} {kind}")
        with conn:  # commits on success, rolls back on error
            yield conn
    finally:
        conn.close()


def _now() -> str:
    return datetime.now(UTC).isoformat()


# --- Projects ------------------------------------------------------------------------------


def _to_dict(row: sqlite3.Row) -> dict:
    return {k: json.loads(row[k]) if k in _JSON_FIELDS else row[k] for k in row.keys()}  # noqa: SIM118 (Row iterates values)


def create_project(**fields) -> None:
    fields = {"created_at": _now(), **fields}
    values = [json.dumps(v) if k in _JSON_FIELDS else v for k, v in fields.items()]
    with _connect() as conn:
        conn.execute(
            f"INSERT INTO projects ({', '.join(fields)}) VALUES ({', '.join('?' * len(fields))})",
            values,
        )


def get_project(project_id: str) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    return None if row is None else _to_dict(row)


def list_projects() -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, title, status, created_at FROM projects ORDER BY created_at DESC"
        ).fetchall()
    return [dict(row) for row in rows]


def recent_progress(limit: int = 5) -> list[dict]:
    """The progress records of the most recent finished projects (for time estimates)."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT progress FROM projects WHERE status = 'ready' ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [json.loads(row[0]) for row in rows]


def update_project(project_id: str, **fields) -> None:
    values = [json.dumps(v) if k in _JSON_FIELDS else v for k, v in fields.items()]
    with _connect() as conn:
        conn.execute(
            f"UPDATE projects SET {', '.join(f'{k} = ?' for k in fields)} WHERE id = ?",
            [*values, project_id],
        )


def delete_project(project_id: str) -> bool:
    with _connect() as conn:
        cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        conn.execute("DELETE FROM conversations WHERE id LIKE ?", (f"{project_id}:%",))
    return cur.rowcount > 0


# --- Chats ---------------------------------------------------------------------------------


def load_messages(conversation_id: str) -> list[ModelMessage]:
    with _connect() as conn:
        row = conn.execute(
            "SELECT messages FROM conversations WHERE id = ?", (conversation_id,)
        ).fetchone()
    return [] if row is None else ModelMessagesTypeAdapter.validate_json(row[0])


def save_messages(conversation_id: str, messages: list[ModelMessage]) -> None:
    now = _now()
    data = ModelMessagesTypeAdapter.dump_json(messages).decode()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO conversations (id, title, created_at, updated_at, messages)
            VALUES (?, '', ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET messages = excluded.messages,
                                          updated_at = excluded.updated_at
            """,
            (conversation_id, now, now, data),
        )


def chat_ids(project_id: str) -> set[str]:
    """Ids of the conversations of a project that have messages."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id FROM conversations WHERE id LIKE ?", (f"{project_id}:%",)
        ).fetchall()
    return {row[0] for row in rows}


def to_display(messages: list[ModelMessage]) -> list[dict]:
    """User prompts and assistant text replies, in order (tool calls left out)."""
    turns: list[dict] = []
    for msg in messages:
        if isinstance(msg, ModelRequest):
            for part in msg.parts:
                if isinstance(part, UserPromptPart) and isinstance(part.content, str):
                    turns.append({"role": "user", "content": part.content})
        elif isinstance(msg, ModelResponse):
            text = "".join(p.content for p in msg.parts if isinstance(p, TextPart))
            if text:
                turns.append({"role": "assistant", "content": text})
    return turns

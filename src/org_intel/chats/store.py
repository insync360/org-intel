"""M12: saved conversations. Every chat belongs to one user; every message keeps the full answer and its route
(the trace events), so reopening a chat shows exactly what was shown the first time.

Two stores with the same interface: Postgres (the app, schema `app`) and a dictionary (tests).
Every read and change takes the user id, so one person can never open, rename or delete another's chat.
"""

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from org_intel.stores.app_schema import APP_SCHEMA, ensure_app_schema


@dataclass
class Chat:
    id: str
    user_id: int
    title: str
    created_at: datetime
    updated_at: datetime

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "created_at": self.created_at.isoformat(),
                "updated_at": self.updated_at.isoformat()}


@dataclass
class StoredMessage:
    id: int
    chat_id: str
    question: str
    answer: dict[str, Any]
    events: list[dict[str, Any]]
    access_level: str
    feedback: int | None = None  # 1 helpful, -1 not helpful
    comment: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "question": self.question, "answer": self.answer, "events": self.events,
                "access_level": self.access_level, "feedback": self.feedback, "comment": self.comment,
                "created_at": self.created_at.isoformat()}


class ChatStore(Protocol):
    def ensure_schema(self) -> None: ...
    def create_chat(self, user_id: int, title: str) -> Chat: ...
    def list_chats(self, user_id: int, limit: int) -> list[Chat]: ...
    def get_chat(self, user_id: int, chat_id: str) -> Chat | None: ...
    def rename_chat(self, user_id: int, chat_id: str, title: str) -> Chat | None: ...
    def delete_chat(self, user_id: int, chat_id: str) -> bool: ...
    def messages(self, chat_id: str) -> list[StoredMessage]: ...
    def add_message(self, chat_id: str, question: str, answer: dict[str, Any], events: list[dict[str, Any]],
                    access_level: str) -> StoredMessage: ...
    def set_feedback(self, user_id: int, message_id: int, value: int | None, comment: str | None) -> bool: ...
    def review(self, kind: str, limit: int) -> list[dict[str, Any]]: ...  # admin: "down" or "unanswered"


def title_from(question: str, max_chars: int) -> str:
    """A chat's name: its first question, cut at a word boundary."""
    q = " ".join(question.split())
    if len(q) <= max_chars:
        return q
    head = q[: max_chars - 1]
    cut = head if q[max_chars - 1] == " " else head.rsplit(" ", 1)[0]  # never half a word
    return (cut or head).rstrip() + "…"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _review_row(m: StoredMessage, username: str) -> dict[str, Any]:
    return {"message_id": m.id, "username": username, "question": m.question,
            "answer": str(m.answer.get("answer", "")), "found": bool(m.answer.get("found")),
            "declined_reason": m.answer.get("declined_reason"), "comment": m.comment,
            "access_level": m.access_level, "created_at": m.created_at.isoformat()}


class MemoryChatStore:
    def __init__(self, usernames: dict[int, str] | None = None) -> None:
        self.chats: dict[str, Chat] = {}
        self.saved: list[StoredMessage] = []
        self._usernames = usernames or {}

    def ensure_schema(self) -> None:
        pass

    def create_chat(self, user_id: int, title: str) -> Chat:
        now = _now()
        chat = Chat(uuid.uuid4().hex, user_id, title, now, now)
        self.chats[chat.id] = chat
        return chat

    def list_chats(self, user_id: int, limit: int) -> list[Chat]:
        mine = [c for c in self.chats.values() if c.user_id == user_id]
        return sorted(mine, key=lambda c: c.updated_at, reverse=True)[:limit]

    def get_chat(self, user_id: int, chat_id: str) -> Chat | None:
        chat = self.chats.get(chat_id)
        return chat if chat and chat.user_id == user_id else None

    def rename_chat(self, user_id: int, chat_id: str, title: str) -> Chat | None:
        chat = self.get_chat(user_id, chat_id)
        if chat:
            chat.title = title
        return chat

    def delete_chat(self, user_id: int, chat_id: str) -> bool:
        if not self.get_chat(user_id, chat_id):
            return False
        del self.chats[chat_id]
        self.saved = [m for m in self.saved if m.chat_id != chat_id]
        return True

    def messages(self, chat_id: str) -> list[StoredMessage]:
        return [m for m in self.saved if m.chat_id == chat_id]

    def add_message(self, chat_id: str, question: str, answer: dict[str, Any], events: list[dict[str, Any]],
                    access_level: str) -> StoredMessage:
        message = StoredMessage(len(self.saved) + 1, chat_id, question, answer, events, access_level)
        self.saved.append(message)
        self.chats[chat_id].updated_at = _now()
        return message

    def set_feedback(self, user_id: int, message_id: int, value: int | None, comment: str | None) -> bool:
        for m in self.saved:
            if m.id == message_id and self.get_chat(user_id, m.chat_id):
                m.feedback, m.comment = value, comment
                return True
        return False

    def review(self, kind: str, limit: int) -> list[dict[str, Any]]:
        wanted = [m for m in reversed(self.saved)
                  if (m.feedback == -1 if kind == "down" else not m.answer.get("found"))]
        return [_review_row(m, self._usernames.get(self.chats[m.chat_id].user_id, "?")) for m in wanted[:limit]]


_CHAT = "id, user_id, title, created_at, updated_at"
_MESSAGE = "id, chat_id, question, answer, events, access_level, feedback, comment, created_at"


def _chat(r: dict[str, Any]) -> Chat:
    return Chat(r["id"], r["user_id"], r["title"], r["created_at"], r["updated_at"])


def _message(r: dict[str, Any]) -> StoredMessage:
    return StoredMessage(r["id"], r["chat_id"], r["question"], r["answer"], r["events"], r["access_level"],
                         r["feedback"], r["comment"], r["created_at"])


class PostgresChatStore:
    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(self._conninfo, row_factory=dict_row)

    def ensure_schema(self) -> None:
        ensure_app_schema(self._conninfo)

    def create_chat(self, user_id: int, title: str) -> Chat:
        with self._connect() as conn:
            row = conn.execute(f"INSERT INTO {APP_SCHEMA}.chats (id, user_id, title) VALUES (%s, %s, %s) "
                               f"RETURNING {_CHAT}", (uuid.uuid4().hex, user_id, title)).fetchone()
        return _chat(row)

    def list_chats(self, user_id: int, limit: int) -> list[Chat]:
        with self._connect() as conn:
            rows = conn.execute(f"SELECT {_CHAT} FROM {APP_SCHEMA}.chats WHERE user_id = %s "
                                "ORDER BY updated_at DESC LIMIT %s", (user_id, limit)).fetchall()
        return [_chat(r) for r in rows]

    def get_chat(self, user_id: int, chat_id: str) -> Chat | None:
        with self._connect() as conn:
            row = conn.execute(f"SELECT {_CHAT} FROM {APP_SCHEMA}.chats WHERE id = %s AND user_id = %s",
                               (chat_id, user_id)).fetchone()
        return _chat(row) if row else None

    def rename_chat(self, user_id: int, chat_id: str, title: str) -> Chat | None:
        with self._connect() as conn:
            row = conn.execute(f"UPDATE {APP_SCHEMA}.chats SET title = %s WHERE id = %s AND user_id = %s "
                               f"RETURNING {_CHAT}", (title, chat_id, user_id)).fetchone()
        return _chat(row) if row else None

    def delete_chat(self, user_id: int, chat_id: str) -> bool:
        with self._connect() as conn:  # its messages go too (ON DELETE CASCADE)
            cur = conn.execute(f"DELETE FROM {APP_SCHEMA}.chats WHERE id = %s AND user_id = %s", (chat_id, user_id))
            return cur.rowcount > 0

    def messages(self, chat_id: str) -> list[StoredMessage]:
        with self._connect() as conn:
            rows = conn.execute(f"SELECT {_MESSAGE} FROM {APP_SCHEMA}.messages WHERE chat_id = %s ORDER BY id",
                                (chat_id,)).fetchall()
        return [_message(r) for r in rows]

    def add_message(self, chat_id: str, question: str, answer: dict[str, Any], events: list[dict[str, Any]],
                    access_level: str) -> StoredMessage:
        safe = lambda v: json.loads(json.dumps(v, default=str))  # noqa: E731 - dates etc. as text
        with self._connect() as conn:
            row = conn.execute(
                f"INSERT INTO {APP_SCHEMA}.messages (chat_id, question, answer, events, access_level) "
                f"VALUES (%s, %s, %s, %s, %s) RETURNING {_MESSAGE}",
                (chat_id, question, Jsonb(safe(answer)), Jsonb(safe(events)), access_level)).fetchone()
            conn.execute(f"UPDATE {APP_SCHEMA}.chats SET updated_at = now() WHERE id = %s", (chat_id,))
        return _message(row)

    def set_feedback(self, user_id: int, message_id: int, value: int | None, comment: str | None) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                f"UPDATE {APP_SCHEMA}.messages m SET feedback = %s, comment = %s FROM {APP_SCHEMA}.chats c "
                "WHERE m.id = %s AND m.chat_id = c.id AND c.user_id = %s", (value, comment, message_id, user_id))
            return cur.rowcount > 0

    def review(self, kind: str, limit: int) -> list[dict[str, Any]]:
        where = "m.feedback = -1" if kind == "down" else "NOT coalesce((m.answer->>'found')::boolean, false)"
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT m.{_MESSAGE.replace(', ', ', m.')}, u.username FROM {APP_SCHEMA}.messages m "
                f"JOIN {APP_SCHEMA}.chats c ON c.id = m.chat_id JOIN {APP_SCHEMA}.users u ON u.id = c.user_id "
                f"WHERE {where} ORDER BY m.id DESC LIMIT %s", (limit,)).fetchall()
        return [_review_row(_message(r), r["username"]) for r in rows]

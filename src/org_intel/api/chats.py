"""M12: saved chats. GET /chats (the sidebar), GET /chats/{id} (reopen one), PATCH (rename), DELETE,
POST /messages/{id}/feedback (thumbs up or down), and GET /admin/feedback (what to improve).

Asking happens in POST /ask/stream (app.py): it takes a chat_id, reads the history from here instead of trusting
the page, and saves the turn when the answer is complete.
"""

from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from org_intel.api.auth import Caller, current_caller, get_config, require_admin
from org_intel.chats.store import Chat, ChatStore, StoredMessage
from org_intel.config.client_config import ClientConfig
from org_intel.config.settings import get_settings
from org_intel.query.rewriter import Turn

HISTORY_TURNS = 20  # earlier turns handed to the pipeline (it uses the last memory.history_turns)
HISTORY_ANSWER_CHARS = 4000


@lru_cache
def get_chat_store() -> ChatStore:
    from org_intel.chats.store import PostgresChatStore
    from org_intel.stores.postgres_store import postgres_conninfo

    store = PostgresChatStore(postgres_conninfo(get_settings()))
    store.ensure_schema()
    return store


def history_of(messages: list[StoredMessage]) -> list[Turn]:
    """The conversation so far, as the rewriter reads it (oldest first)."""
    return [Turn(m.question, str(m.answer.get("answer", ""))[:HISTORY_ANSWER_CHARS]) for m in messages[-HISTORY_TURNS:]]


def own_chat(caller: Caller, chat_id: str, store: ChatStore) -> Chat:
    """The caller's chat, or 404 (also for someone else's chat: nobody can tell which ids exist)."""
    chat = store.get_chat(caller.user.id, chat_id) if caller.user else None
    if chat is None:
        raise HTTPException(404, "No such chat")
    return chat


router = APIRouter(dependencies=[Depends(current_caller)])


class Rename(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class Rating(BaseModel):
    value: int | None = Field(default=None, ge=-1, le=1)  # 1 helpful, -1 not helpful, null/0 cleared
    comment: str | None = Field(default=None, max_length=1000)


@router.get("/chats")
def list_chats(caller: Caller = Depends(current_caller), config: ClientConfig = Depends(get_config),
               store: ChatStore = Depends(get_chat_store)) -> dict:
    if caller.user is None:
        return {"chats": []}
    return {"chats": [c.to_dict() for c in store.list_chats(caller.user.id, config.chats.list_limit)]}


@router.get("/chats/{chat_id}")
def open_chat(chat_id: str, caller: Caller = Depends(current_caller), store: ChatStore = Depends(get_chat_store)) -> dict:
    chat = own_chat(caller, chat_id, store)
    return {"chat": chat.to_dict(), "messages": [m.to_dict() for m in store.messages(chat.id)]}


@router.patch("/chats/{chat_id}")
def rename_chat(chat_id: str, body: Rename, caller: Caller = Depends(current_caller),
                store: ChatStore = Depends(get_chat_store)) -> dict:
    own_chat(caller, chat_id, store)
    chat = store.rename_chat(caller.user.id, chat_id, " ".join(body.title.split()))  # type: ignore[union-attr]
    return chat.to_dict()  # type: ignore[union-attr]


@router.delete("/chats/{chat_id}")
def delete_chat(chat_id: str, caller: Caller = Depends(current_caller), store: ChatStore = Depends(get_chat_store)) -> dict:
    own_chat(caller, chat_id, store)
    store.delete_chat(caller.user.id, chat_id)  # type: ignore[union-attr]
    return {"deleted": chat_id}


@router.post("/messages/{message_id}/feedback")
def rate(message_id: int, body: Rating, caller: Caller = Depends(current_caller),
         store: ChatStore = Depends(get_chat_store)) -> dict:
    value = body.value or None
    if caller.user is None or not store.set_feedback(caller.user.id, message_id, value, body.comment or None):
        raise HTTPException(404, "No such message")
    return {"message_id": message_id, "feedback": value}


admin_router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])


@admin_router.get("/feedback")
def review(kind: str = Query(default="down", pattern="^(down|unanswered)$"),
           store: ChatStore = Depends(get_chat_store)) -> dict:
    """Answers rated 👎 ("down") or questions that got no answer ("unanswered"), newest first, from everyone."""
    return {"kind": kind, "items": store.review(kind, 200)}

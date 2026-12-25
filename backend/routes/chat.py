import logging
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from database.database import get_db
from services import ai_limits
from services.auth_service import get_current_user
from models.chat import ChatConversation, ChatMessageRow
from models.user import User
from services.entitlements import is_pro
from services.llm_service import chat_with_sources

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])

# One message can't be longer than this; longer requests get a 422.
MAX_MESSAGE_CHARS = 4000
# A request can't carry more than this many messages.
MAX_MESSAGES = 100
# Only the most recent part of the conversation goes to the model, so a long
# chat doesn't cost more and more per message.
CONTEXT_MESSAGES = 12
CONTEXT_CHARS = 12_000
# History list and one conversation's messages are capped at these.
MAX_CONVERSATIONS_LISTED = 100
MAX_MESSAGES_RETURNED = 500
TITLE_CHARS = 80


class ChatMessage(BaseModel):
    role: str  # "user" or "assistant"
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)

    @field_validator("role")
    @classmethod
    def _role(cls, v: str) -> str:
        if v not in ("user", "assistant"):
            raise ValueError("role must be 'user' or 'assistant'")
        return v

    @field_validator("content")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("message is empty")
        return v


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=MAX_MESSAGES)
    # Saved history: ``save`` keeps this question and its answer, in
    # ``conversation_id`` if given, else in a new conversation. Older app
    # versions send neither, and nothing is saved for them.
    save: bool = False
    conversation_id: UUID | None = None

    @model_validator(mode="after")
    def _ends_with_user(self):
        if self.messages[-1].role != "user":
            raise ValueError("the last message must be from the user")
        return self


class ChatSource(BaseModel):
    id: str
    citation: str


class ChatResponse(BaseModel):
    reply: str
    # ``grounded`` means reference material was supplied to the model. A
    # free-text reply cannot prove which sources it used, so confidence stays
    # low even when sources are listed.
    sources: list[ChatSource] = Field(default_factory=list)
    grounded: bool = False
    confidence: Literal["low", "medium", "high"] = "low"
    # Chat messages left today; None when there is no daily limit.
    remaining_today: int | None = None
    # Where this exchange was saved; None when it wasn't.
    conversation_id: UUID | None = None


class ConversationSummary(BaseModel):
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime
    message_count: int


class SavedMessage(BaseModel):
    role: str
    content: str
    created_at: datetime


class ConversationOut(BaseModel):
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime
    messages: list[SavedMessage]


class UsageOut(BaseModel):
    chat_remaining_today: int | None
    diagnosis_remaining_today: int | None


def recent_context(messages: list[ChatMessage]) -> list[dict]:
    """The newest messages that fit the context budget, oldest first. Always
    keeps the last user message."""
    picked: list[dict] = []
    total = 0
    for m in reversed(messages[-CONTEXT_MESSAGES:]):
        if picked and total + len(m.content) > CONTEXT_CHARS:
            break
        picked.append({"role": m.role, "content": m.content})
        total += len(m.content)
    picked.reverse()
    # A conversation sent to the model should start with the user.
    while len(picked) > 1 and picked[0]["role"] != "user":
        picked.pop(0)
    return picked


def _too_many(exc: ai_limits.LimitExceeded) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail=exc.message,
        headers={"Retry-After": str(exc.retry_after)},
    )


def _title(text: str) -> str:
    title = " ".join(text.split())
    if len(title) > TITLE_CHARS:
        title = title[: TITLE_CHARS - 1].rstrip() + "\u2026"
    return title or "Conversation"


def _owned_conversation(db: Session, user: User, conversation_id: UUID) -> ChatConversation:
    conversation = db.get(ChatConversation, conversation_id)
    if conversation is None or conversation.user_id != user.id:
        # 404 either way, so ids of other people's chats can't be probed.
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conversation


def _save_exchange(
    db: Session,
    user: User,
    conversation: ChatConversation | None,
    question: str,
    asked_at: datetime,
    reply: str,
) -> UUID | None:
    """Stores one question and its answer. A failure here never costs the
    driver the answer they already paid for, so it is logged, not raised."""
    try:
        answered_at = datetime.now(timezone.utc)
        if conversation is None:
            conversation = ChatConversation(user_id=user.id, title=_title(question), created_at=asked_at)
            db.add(conversation)
            db.flush()
        conversation.updated_at = answered_at
        db.add(ChatMessageRow(conversation_id=conversation.id, role="user", content=question, created_at=asked_at))
        db.add(
            ChatMessageRow(conversation_id=conversation.id, role="assistant", content=reply, created_at=answered_at)
        )
        db.commit()
        return conversation.id
    except Exception:
        db.rollback()
        logger.exception("Could not save a chat exchange")
        return None


@router.post("/", response_model=ChatResponse)
def send_chat(payload: ChatRequest, db=Depends(get_db), user: User = Depends(get_current_user)):
    if not is_pro(db, user):
        # 402 lets the app show the upgrade screen instead of an error.
        raise HTTPException(status_code=402, detail="AI chat is part of AutoIntel Pro.")
    conversation = None
    if payload.conversation_id is not None:
        conversation = _owned_conversation(db, user, payload.conversation_id)
    asked_at = datetime.now(timezone.utc)
    try:
        ai_limits.chat_burst.hit(str(user.id))
        result = chat_with_sources(
            recent_context(payload.messages),
            on_llm_call=lambda: ai_limits.consume(db, user.id, "chat"),
        )
    except ai_limits.LimitExceeded as exc:
        raise _too_many(exc) from exc
    conversation_id = None
    if payload.save or conversation is not None:
        conversation_id = _save_exchange(
            db, user, conversation, payload.messages[-1].content, asked_at, result["reply"]
        )
    return ChatResponse(
        **result,
        remaining_today=ai_limits.remaining_today(db, user.id, "chat"),
        conversation_id=conversation_id,
    )


@router.get("/usage", response_model=UsageOut)
def usage(db=Depends(get_db), user: User = Depends(get_current_user)):
    """What's left of today's AI allowance, for the app to show."""
    return UsageOut(
        chat_remaining_today=ai_limits.remaining_today(db, user.id, "chat"),
        diagnosis_remaining_today=ai_limits.remaining_today(db, user.id, "diagnosis"),
    )


# ------------------------------------------------------------------ history
# Reading and deleting saved chats needs no Pro: a driver whose plan lapsed
# can still see and remove what they wrote.


@router.get("/conversations", response_model=list[ConversationSummary])
def list_conversations(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """The driver's saved conversations, most recent first."""
    counts = (
        db.query(ChatMessageRow.conversation_id, func.count(ChatMessageRow.id).label("n"))
        .group_by(ChatMessageRow.conversation_id)
        .subquery()
    )
    rows = (
        db.query(ChatConversation, counts.c.n)
        .outerjoin(counts, counts.c.conversation_id == ChatConversation.id)
        .filter(ChatConversation.user_id == user.id)
        .order_by(ChatConversation.updated_at.desc())
        .limit(MAX_CONVERSATIONS_LISTED)
        .all()
    )
    return [
        ConversationSummary(
            id=c.id, title=c.title, created_at=c.created_at, updated_at=c.updated_at, message_count=n or 0
        )
        for c, n in rows
    ]


@router.get("/conversations/{conversation_id}", response_model=ConversationOut)
def get_conversation(conversation_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    conversation = _owned_conversation(db, user, conversation_id)
    # The newest messages, shown oldest first.
    newest = (
        db.query(ChatMessageRow)
        .filter(ChatMessageRow.conversation_id == conversation.id)
        .order_by(ChatMessageRow.created_at.desc())
        .limit(MAX_MESSAGES_RETURNED)
        .all()
    )
    return ConversationOut(
        id=conversation.id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        messages=[SavedMessage(role=m.role, content=m.content, created_at=m.created_at) for m in reversed(newest)],
    )


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: UUID, db: Session = Depends(get_db), user: User = Depends(get_current_user)
):
    conversation = _owned_conversation(db, user, conversation_id)
    delete_conversations(db, [conversation.id])
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def delete_conversations(db: Session, conversation_ids: list) -> None:
    """Deletes conversations and their messages. Messages go explicitly, so
    this works where the database doesn't enforce ON DELETE CASCADE."""
    if not conversation_ids:
        return
    db.query(ChatMessageRow).filter(ChatMessageRow.conversation_id.in_(conversation_ids)).delete(
        synchronize_session=False
    )
    db.query(ChatConversation).filter(ChatConversation.id.in_(conversation_ids)).delete(synchronize_session=False)

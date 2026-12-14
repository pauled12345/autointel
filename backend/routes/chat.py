from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator

from database.database import get_db
from services import ai_limits
from services.auth_service import get_current_user
from models.user import User
from services.entitlements import is_pro
from services.llm_service import chat_with_sources

router = APIRouter(prefix="/chat", tags=["chat"])

# One message can't be longer than this; longer requests get a 422.
MAX_MESSAGE_CHARS = 4000
# A request can't carry more than this many messages.
MAX_MESSAGES = 100
# Only the most recent part of the conversation goes to the model, so a long
# chat doesn't cost more and more per message.
CONTEXT_MESSAGES = 12
CONTEXT_CHARS = 12_000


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


@router.post("/", response_model=ChatResponse)
def send_chat(payload: ChatRequest, db=Depends(get_db), user: User = Depends(get_current_user)):
    if not is_pro(db, user):
        # 402 lets the app show the upgrade screen instead of an error.
        raise HTTPException(status_code=402, detail="AI chat is part of AutoIntel Pro.")
    try:
        ai_limits.chat_burst.hit(str(user.id))
        result = chat_with_sources(
            recent_context(payload.messages),
            on_llm_call=lambda: ai_limits.consume(db, user.id, "chat"),
        )
    except ai_limits.LimitExceeded as exc:
        raise _too_many(exc) from exc
    return ChatResponse(**result, remaining_today=ai_limits.remaining_today(db, user.id, "chat"))


@router.get("/usage", response_model=UsageOut)
def usage(db=Depends(get_db), user: User = Depends(get_current_user)):
    """What's left of today's AI allowance, for the app to show."""
    return UsageOut(
        chat_remaining_today=ai_limits.remaining_today(db, user.id, "chat"),
        diagnosis_remaining_today=ai_limits.remaining_today(db, user.id, "diagnosis"),
    )

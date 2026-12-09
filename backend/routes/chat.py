from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from database.database import get_db
from services.auth_service import get_current_user
from models.user import User
from services.entitlements import is_pro
from services.llm_service import chat_with_sources
from services.usage import chat_retry_after
from utils.config import settings
from utils.rate_limit import too_many

router = APIRouter(prefix="/chat", tags=["chat"])


class ChatMessage(BaseModel):
    role: str  # "user" or "assistant"
    content: str = Field(min_length=1, max_length=settings.chat_max_message_chars)

    @field_validator("role")
    @classmethod
    def _role(cls, v: str) -> str:
        if v not in ("user", "assistant"):
            raise ValueError("role must be 'user' or 'assistant'")
        return v


class ChatRequest(BaseModel):
    # Bounded so one request can't become an arbitrarily large (expensive) prompt.
    messages: list[ChatMessage] = Field(min_length=1, max_length=settings.chat_max_messages)

    @field_validator("messages")
    @classmethod
    def _ends_with_user(cls, messages: list[ChatMessage]) -> list[ChatMessage]:
        if messages[-1].role != "user":
            raise ValueError("the last message must be from the user")
        return messages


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


@router.post("/", response_model=ChatResponse)
def send_chat(payload: ChatRequest, db=Depends(get_db), user: User = Depends(get_current_user)):
    if not is_pro(db, user):
        # 402 lets the app show the upgrade screen instead of an error.
        raise HTTPException(status_code=402, detail="AI chat is part of AutoIntel Pro.")
    wait = chat_retry_after(user.id)
    if wait is not None:
        raise too_many(wait, "Daily AI chat limit reached. It resets within 24 hours.")
    messages = [{"role": m.role, "content": m.content} for m in payload.messages]
    return ChatResponse(**chat_with_sources(messages))

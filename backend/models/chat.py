"""Saved AI mechanic conversations, so a driver can reopen and continue them.

Separate tables so ``create_all`` adds them to an existing database;
migration 0005 adds them for Alembic-managed databases.
"""

from sqlalchemy import Column, DateTime, ForeignKey, Index, String, Text, Uuid, func

from database.database import Base
from models.base_mixin import UUIDMixin


class ChatConversation(Base, UUIDMixin):
    __tablename__ = "chat_conversations"

    user_id = Column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    # The start of the first question, shown in the history list.
    title = Column(String(80), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    # Last message time: the history list is newest first.
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ChatMessageRow(Base, UUIDMixin):
    __tablename__ = "chat_messages"
    __table_args__ = (Index("ix_chat_messages_conversation_created", "conversation_id", "created_at"),)

    conversation_id = Column(
        Uuid(as_uuid=True), ForeignKey("chat_conversations.id", ondelete="CASCADE"), nullable=False
    )
    role = Column(String(16), nullable=False)  # user | assistant
    content = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

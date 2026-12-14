"""How many AI model calls a user made on a given day, per kind.

Its own table, like ``entitlements``, so ``create_all`` adds it to an existing
database; migration 0003 adds it for Alembic-managed databases.
"""

from sqlalchemy import Column, Date, ForeignKey, Integer, String, Uuid

from database.database import Base


class AiUsage(Base):
    __tablename__ = "ai_usage"

    user_id = Column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    day = Column(Date, primary_key=True)  # UTC
    kind = Column(String(16), primary_key=True)  # chat | diagnosis
    count = Column(Integer, nullable=False, default=0)

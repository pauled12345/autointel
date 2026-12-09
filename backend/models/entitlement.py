"""What a user has paid for. One row per user; absent row means the free plan.

Kept in its own table (rather than columns on ``users``) so ``create_all`` can
add it to an existing database without a migration.
"""

from sqlalchemy import Column, DateTime, ForeignKey, String, Uuid, func

from database.database import Base


class Entitlement(Base):
    __tablename__ = "entitlements"

    user_id = Column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    plan = Column(String, nullable=False, default="free")      # free | pro
    expires_at = Column(DateTime(timezone=True), nullable=True)  # pro access ends here
    source = Column(String, nullable=True)                     # google_play | manual
    product_id = Column(String, nullable=True)
    # Google's purchase token; unique so one purchase can't unlock two accounts.
    purchase_token = Column(String, nullable=True, unique=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

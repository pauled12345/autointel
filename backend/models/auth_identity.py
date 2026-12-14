"""Links a Firebase Authentication account to a local ``users`` row.

Kept in its own table (rather than a column on ``users``) so ``create_all``
adds it to the deployed database without a migration, the same approach as
``entitlements``. ``firebase_uid`` is unique: one Firebase account maps to
exactly one AutoIntel user.
"""

from sqlalchemy import Column, DateTime, ForeignKey, String, Uuid, func
from sqlalchemy.orm import relationship

from database.database import Base


class AuthIdentity(Base):
    __tablename__ = "auth_identities"

    firebase_uid = Column(String(128), primary_key=True)
    user_id = Column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # "password", "google.com", ... as reported by Firebase at link time.
    provider = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    user = relationship("User", back_populates="identities")

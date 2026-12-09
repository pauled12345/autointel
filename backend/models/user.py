from sqlalchemy import Column, Integer, String
from sqlalchemy.orm import relationship

from database.database import Base
from models.base_mixin import UUIDMixin, TimestampMixin


class User(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "users"

    # Stored lowercased and trimmed (schemas/auth.py), unique at database level.
    email = Column(String, unique=True, nullable=False, index=True)
    password_hash = Column(String, nullable=False)
    display_name = Column(String, nullable=True)
    # Bumped to revoke every token issued so far (logout, password change).
    token_version = Column(Integer, nullable=False, default=0, server_default="0")

    vehicles = relationship("Vehicle", back_populates="owner", cascade="all, delete-orphan")

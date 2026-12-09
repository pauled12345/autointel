from sqlalchemy import Column, DateTime, ForeignKey, Index, Numeric, String, Uuid
from sqlalchemy.orm import relationship

from database.database import Base
from models.base_mixin import TimestampMixin, UUIDMixin


class DiagnosticSession(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "diagnostic_sessions"
    __table_args__ = (
        # A retried "start session" from the app (same client_id) returns the
        # session it already created instead of opening a second one.
        Index("uq_diagnostic_sessions_vehicle_client", "vehicle_id", "client_id", unique=True),
    )

    vehicle_id = Column(Uuid(as_uuid=True), ForeignKey("vehicles.id"), nullable=False, index=True)
    client_id = Column(String(64), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=False)
    ended_at = Column(DateTime(timezone=True), nullable=True)

    vehicle = relationship("Vehicle", back_populates="diagnostic_sessions")
    fault_codes = relationship("FaultCode", back_populates="session", cascade="all, delete-orphan")
    sensor_readings = relationship("SensorReading", back_populates="session", cascade="all, delete-orphan")


class FaultCode(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "fault_codes"
    __table_args__ = (
        # One scan session reports each code once; a resubmission (network
        # retry, offline sync) returns the stored record, and never pays for a
        # second LLM call.
        Index("uq_fault_codes_session_code", "session_id", "code", unique=True),
    )

    session_id = Column(Uuid(as_uuid=True), ForeignKey("diagnostic_sessions.id"), nullable=False, index=True)
    # Exactly as read from the vehicle (validated + uppercased). Nothing the
    # model returns is ever written here.
    code = Column(String, nullable=False)
    raw_description = Column(String, nullable=True)
    ai_explanation = Column(String, nullable=True)     # Diagnosis JSON (ai/schemas.py)
    severity = Column(String, nullable=True)           # low/medium/high/critical
    status = Column(String, default="active")          # active/cleared

    session = relationship("DiagnosticSession", back_populates="fault_codes")


class SensorReading(Base, UUIDMixin):
    __tablename__ = "sensor_readings"
    __table_args__ = (
        Index("uq_sensor_readings_session_client", "session_id", "client_id", unique=True),
        Index("ix_sensor_readings_session_recorded", "session_id", "recorded_at"),
    )

    session_id = Column(Uuid(as_uuid=True), ForeignKey("diagnostic_sessions.id"), nullable=False)
    client_id = Column(String(64), nullable=True)
    pid = Column(String, nullable=False)     # canonical name, e.g. "RPM", "COOLANT_TEMP"
    value = Column(Numeric, nullable=False)
    unit = Column(String, nullable=True)
    recorded_at = Column(DateTime(timezone=True), nullable=False)

    session = relationship("DiagnosticSession", back_populates="sensor_readings")

import json
import logging
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.database import get_db
from models.diagnostic import DiagnosticSession, FaultCode, SensorReading
from models.user import User
from models.vehicle import Vehicle
from schemas.diagnostic import (
    DiagnosticSessionCreate,
    DiagnosticSessionOut,
    FaultCodeCreate,
    FaultCodeOut,
    SensorReadingBatch,
    SensorReadingCreate,
)
from services.auth_service import get_current_user
from services.entitlements import is_pro
from services.llm_service import explain_fault_code, explain_fault_code_free
from services.usage import allow_llm_diagnosis

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/diagnostics", tags=["diagnostics"])

# An open session older than this was abandoned (app killed, phone died).
STALE_SESSION_AFTER = timedelta(hours=12)


def _owned_vehicle(db: Session, user_id, vehicle_id: UUID) -> Vehicle:
    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id, Vehicle.user_id == user_id).first()
    if not vehicle:
        raise HTTPException(status_code=404, detail="Vehicle not found")
    return vehicle


def _owned_session(db: Session, user_id, session_id: UUID) -> DiagnosticSession:
    """404 for both "missing" and "someone else's", so ids can't be probed."""
    session = (
        db.query(DiagnosticSession)
        .join(Vehicle, Vehicle.id == DiagnosticSession.vehicle_id)
        .filter(DiagnosticSession.id == session_id, Vehicle.user_id == user_id)
        .first()
    )
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


def _close_stale_sessions(db: Session, vehicle_id: UUID) -> None:
    """Ends sessions that were never closed, at their last recorded activity."""
    cutoff = datetime.now(timezone.utc) - STALE_SESSION_AFTER
    stale = (
        db.query(DiagnosticSession)
        .filter(
            DiagnosticSession.vehicle_id == vehicle_id,
            DiagnosticSession.ended_at.is_(None),
            DiagnosticSession.started_at < cutoff,
        )
        .all()
    )
    for session in stale:
        last_reading = (
            db.query(func.max(SensorReading.recorded_at))
            .filter(SensorReading.session_id == session.id)
            .scalar()
        )
        session.ended_at = last_reading or session.started_at


@router.post("/sessions", response_model=DiagnosticSessionOut)
def start_session(payload: DiagnosticSessionCreate, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    _owned_vehicle(db, user.id, payload.vehicle_id)
    if payload.client_id:
        existing = (
            db.query(DiagnosticSession)
            .filter(
                DiagnosticSession.vehicle_id == payload.vehicle_id,
                DiagnosticSession.client_id == payload.client_id,
            )
            .first()
        )
        if existing:
            return existing

    _close_stale_sessions(db, payload.vehicle_id)
    session = DiagnosticSession(
        vehicle_id=payload.vehicle_id,
        client_id=payload.client_id,
        started_at=datetime.now(timezone.utc),
    )
    db.add(session)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()  # a concurrent retry with the same client_id won
        return (
            db.query(DiagnosticSession)
            .filter(
                DiagnosticSession.vehicle_id == payload.vehicle_id,
                DiagnosticSession.client_id == payload.client_id,
            )
            .one()
        )
    db.refresh(session)
    return session


@router.post("/sessions/{session_id}/end", response_model=DiagnosticSessionOut)
def end_session(session_id: UUID, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    session = _owned_session(db, user.id, session_id)
    if session.ended_at is None:  # idempotent: a retry keeps the first end time
        session.ended_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(session)
    return session


def _existing_fault(db: Session, session_id: UUID, code: str) -> FaultCode | None:
    return db.query(FaultCode).filter(FaultCode.session_id == session_id, FaultCode.code == code).first()


@router.post("/fault-codes", response_model=FaultCodeOut)
def report_fault_code(payload: FaultCodeCreate, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)):
    """Stores a fault code read from the vehicle with its diagnosis.

    Idempotent per (session, code): reporting the same code again returns the
    stored record without another LLM call. The stored ``code`` is always the
    validated value the vehicle reported; the diagnosis never changes it."""
    session = _owned_session(db, user.id, payload.session_id)
    existing = _existing_fault(db, session.id, payload.code)
    if existing:
        return existing

    vehicle = _owned_vehicle(db, user.id, session.vehicle_id)
    # The LLM call happens outside any open write so a slow provider never
    # holds a transaction (or a row lock) open.
    if is_pro(db, user) and allow_llm_diagnosis(user.id):
        ai_result = explain_fault_code(
            payload.code,
            payload.raw_description,
            make=vehicle.make,
            model=vehicle.model,
            year=vehicle.year,
        )
    else:
        # Free plan, or a Pro user past the daily cap: the verified KB answer,
        # no LLM cost.
        ai_result = explain_fault_code_free(payload.code)

    fault = FaultCode(
        session_id=session.id,
        code=payload.code,
        raw_description=payload.raw_description,
        ai_explanation=json.dumps(ai_result),
        severity=ai_result.get("severity"),
        status="active",
    )
    db.add(fault)
    try:
        db.commit()
    except IntegrityError:
        # A concurrent duplicate submission stored it first.
        db.rollback()
        existing = _existing_fault(db, session.id, payload.code)
        if existing is None:
            raise
        return existing
    db.refresh(fault)
    return fault


@router.get("/sessions/{session_id}/fault-codes", response_model=list[FaultCodeOut])
def list_fault_codes(session_id: UUID, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    _owned_session(db, user.id, session_id)
    return (
        db.query(FaultCode)
        .filter(FaultCode.session_id == session_id)
        .order_by(FaultCode.created_at, FaultCode.code)
        .all()
    )


def _store_readings(db: Session, session_id: UUID, readings) -> int:
    """Inserts readings, skipping client_ids already stored. Returns how many
    were new. All-or-nothing: one transaction for the batch."""
    client_ids = [reading.client_id for reading in readings if reading.client_id]
    known: set[str] = set()
    if client_ids:
        known = {
            row[0]
            for row in db.query(SensorReading.client_id).filter(
                SensorReading.session_id == session_id, SensorReading.client_id.in_(client_ids)
            )
        }
    added = 0
    for reading in readings:
        if reading.client_id and reading.client_id in known:
            continue
        if reading.client_id:
            known.add(reading.client_id)
        db.add(
            SensorReading(
                session_id=session_id,
                client_id=reading.client_id,
                pid=reading.pid,
                value=reading.value,
                unit=reading.unit,
                recorded_at=reading.recorded_at,
            )
        )
        added += 1
    try:
        db.commit()
    except IntegrityError:
        # A concurrent upload of the same batch got there first.
        db.rollback()
        return 0
    return added


@router.post("/sensor-readings")
def report_sensor_reading(payload: SensorReadingCreate, db: Session = Depends(get_db),
                          user: User = Depends(get_current_user)):
    _owned_session(db, user.id, payload.session_id)
    added = _store_readings(db, payload.session_id, [payload])
    return {"status": "ok", "stored": added}


@router.post("/sensor-readings/batch")
def report_sensor_readings(payload: SensorReadingBatch, db: Session = Depends(get_db),
                           user: User = Depends(get_current_user)):
    """Up to 500 readings in one request (live polling, offline sync).
    Readings with a client_id already stored are skipped, so a retried upload
    never duplicates data."""
    _owned_session(db, user.id, payload.session_id)
    added = _store_readings(db, payload.session_id, payload.readings)
    return {"status": "ok", "stored": added, "skipped": len(payload.readings) - added}

"""Sends due maintenance reminders from inside the API process.

Render's free plan has no free cron job, so the API checks for overdue services
itself every few hours (MAINTENANCE_REMINDER_INTERVAL_HOURS). Running often is
safe: a reminder already sent in the last 14 days is skipped, so no driver gets
the same one twice.

The free web service sleeps when nobody uses it. The check then runs on the
next wake-up, a minute after start, which is when drivers open the app anyway.
``python -m scripts.send_reminders`` still works for an external scheduler.
"""

from __future__ import annotations

import logging
import threading

from database.database import SessionLocal
from services.notification_service import send_due_maintenance_reminders

logger = logging.getLogger(__name__)

_stop = threading.Event()
_thread: threading.Thread | None = None


def run_once() -> int:
    """One pass over every vehicle. Returns how many reminders went out."""
    with SessionLocal() as db:
        return send_due_maintenance_reminders(db)


def _loop(interval_s: float, first_delay_s: float) -> None:
    # Wait before the first run so a cold start answers its first request fast.
    if _stop.wait(first_delay_s):
        return
    while True:
        try:
            sent = run_once()
            if sent:
                logger.info("Sent %d maintenance reminder(s)", sent)
        except Exception:  # a bad run must not end the loop
            logger.exception("Maintenance reminder run failed")
        if _stop.wait(interval_s):
            return


def start(interval_hours: float, *, first_delay_s: float = 60.0) -> bool:
    """Starts the background loop once. Returns False when it is turned off
    (``interval_hours`` <= 0) or already running."""
    global _thread
    if interval_hours <= 0 or (_thread is not None and _thread.is_alive()):
        return False
    _stop.clear()
    _thread = threading.Thread(
        target=_loop,
        args=(interval_hours * 3600, first_delay_s),
        name="maintenance-reminders",
        daemon=True,
    )
    _thread.start()
    return True


def stop(timeout_s: float = 5.0) -> None:
    global _thread
    _stop.set()
    if _thread is not None:
        _thread.join(timeout_s)
    _thread = None

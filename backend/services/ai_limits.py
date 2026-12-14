"""Per-user limits on AI model calls.

Two layers:

- A daily allowance per kind ("chat", "diagnosis"), stored in ``ai_usage`` so
  it survives restarts. Only real model calls count.
- A per-minute burst limit for chat, kept in memory. Render runs one instance,
  so in-memory is enough; with several instances each would allow its own
  burst, while the daily allowance still holds across all of them.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from models.ai_usage import AiUsage
from utils.config import settings

KINDS = ("chat", "diagnosis")


class LimitExceeded(Exception):
    """The user is over a limit. ``retry_after`` is in seconds."""

    def __init__(self, message: str, retry_after: int):
        super().__init__(message)
        self.message = message
        self.retry_after = max(1, int(retry_after))


def _today() -> datetime:
    return datetime.now(timezone.utc)


def _daily_limit(kind: str) -> int:
    return settings.ai_chat_daily_limit if kind == "chat" else settings.ai_diagnosis_daily_limit


def _seconds_to_midnight(now: datetime) -> int:
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int((tomorrow - now).total_seconds())


def _message(kind: str, limit: int) -> str:
    what = "AI chat messages" if kind == "chat" else "AI diagnoses"
    return f"You've used today's {limit} {what}. The allowance resets at midnight UTC."


def used_today(db: Session, user_id, kind: str) -> int:
    row = db.get(AiUsage, (user_id, _today().date(), kind))
    return row.count if row else 0


def remaining_today(db: Session, user_id, kind: str) -> int | None:
    """None means unlimited."""
    limit = _daily_limit(kind)
    if limit <= 0:
        return None
    return max(0, limit - used_today(db, user_id, kind))


def consume(db: Session, user_id, kind: str) -> None:
    """Counts one model call, or raises :class:`LimitExceeded` if the day's
    allowance is used up. Commits on its own."""
    if kind not in KINDS:
        raise ValueError(f"unknown AI usage kind {kind!r}")
    now = _today()
    day = now.date()
    limit = _daily_limit(kind)

    if db.get(AiUsage, (user_id, day, kind)) is None:
        db.add(AiUsage(user_id=user_id, day=day, kind=kind, count=0))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()  # another request created it first

    # One conditional UPDATE: concurrent requests can't both take the last slot.
    stmt = update(AiUsage).where(
        AiUsage.user_id == user_id, AiUsage.day == day, AiUsage.kind == kind
    )
    if limit > 0:
        stmt = stmt.where(AiUsage.count < limit)
    result = db.execute(stmt.values(count=AiUsage.count + 1))
    db.commit()
    if result.rowcount == 0:
        raise LimitExceeded(_message(kind, limit), _seconds_to_midnight(now))


class SlidingWindowLimiter:
    """At most ``limit`` events per ``window`` seconds per key."""

    def __init__(self, limit_fn, window: float = 60.0, clock=time.monotonic):
        self._limit_fn = limit_fn
        self._window = window
        self._clock = clock
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str) -> None:
        limit = self._limit_fn()
        if limit <= 0:
            return
        now = self._clock()
        with self._lock:
            events = self._events[key]
            while events and now - events[0] >= self._window:
                events.popleft()
            if len(events) >= limit:
                retry = self._window - (now - events[0])
                raise LimitExceeded("You're sending messages too fast. Wait a moment and try again.", retry)
            events.append(now)
            if len(self._events) > 10_000:  # drop idle keys so memory stays bounded
                for k in [k for k, v in self._events.items() if not v]:
                    del self._events[k]

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


chat_burst = SlidingWindowLimiter(lambda: settings.ai_chat_per_minute)

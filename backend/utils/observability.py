"""Structured logging, request ids and per-request timing.

Every log line is one JSON object (LOG_FORMAT=json) carrying the request id of
the HTTP request it belongs to, so one diagnosis can be followed through
retrieval, cache and provider calls. Field names follow OpenTelemetry's
semantic conventions (http.route, http.status_code, duration_ms) so moving to
an OTel exporter later is a transport change, not a rename.

Never logged: passwords, tokens (JWT, purchase, RTDN), API keys, query strings.
The redaction filter is a backstop for mistakes, not a licence to log them.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import sys
import time
import uuid
from datetime import datetime, timezone

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)

_REDACTIONS = [
    # Bearer / JWT-looking strings
    (re.compile(r"(?i)bearer\s+[a-z0-9\-_.=]+"), "Bearer [redacted]"),
    (re.compile(r"eyJ[a-zA-Z0-9_-]{8,}\.[a-zA-Z0-9_-]{8,}\.[a-zA-Z0-9_-]+"), "[redacted-jwt]"),
    # OpenAI / Google API keys
    (re.compile(r"sk-[A-Za-z0-9_-]{16,}"), "[redacted-key]"),
    (re.compile(r"AIza[0-9A-Za-z_-]{20,}"), "[redacted-key]"),
    # key=value secrets in URLs or messages
    (re.compile(r"(?i)(password|token|secret|api_key|key)=([^&\s]+)"), r"\1=[redacted]"),
    # Play purchase-token path segments
    (re.compile(r"(/tokens/)[^/\s:?]+"), r"\1[redacted]"),
]

# Attributes every LogRecord has; anything else was passed via ``extra=``.
_STANDARD = set(vars(logging.makeLogRecord({}))) | {"message", "asctime"}


def redact(text: str) -> str:
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


class _ContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": redact(record.getMessage()),
        }
        if getattr(record, "request_id", None):
            entry["request_id"] = record.request_id
        for key, value in vars(record).items():
            if key not in _STANDARD and key != "request_id" and not key.startswith("_"):
                entry[key] = value if isinstance(value, (int, float, bool, type(None))) else redact(str(value))
        if record.exc_info:
            entry["exc"] = redact(self.formatException(record.exc_info))
        return json.dumps(entry, ensure_ascii=False)


class TextFormatter(logging.Formatter):
    def __init__(self):
        super().__init__("%(asctime)s %(levelname)-7s %(name)s [%(request_id)s] %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def configure_logging(level: str = "INFO", fmt: str = "json") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(_ContextFilter())
    handler.setFormatter(JsonFormatter() if fmt == "json" else TextFormatter())
    root = logging.getLogger()
    for existing in list(root.handlers):
        if getattr(existing, "_autointel", False):
            root.removeHandler(existing)
    handler._autointel = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(level.upper())
    # uvicorn's access log repeats what RequestContextMiddleware logs, but with
    # the raw query string (which may carry the RTDN token). Silence it.
    logging.getLogger("uvicorn.access").disabled = True


_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
_access_log = logging.getLogger("autointel.http")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Assigns a request id (or keeps a sane client-supplied one), times the
    request, and logs one line per request. Echoes the id in X-Request-ID."""

    async def dispatch(self, request: Request, call_next):
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if _REQUEST_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            route = request.scope.get("route")
            _access_log.info(
                "request",
                extra={
                    "http.method": request.method,
                    # The route template (/diagnostics/sessions/{session_id}),
                    # never the query string.
                    "http.route": getattr(route, "path", request.url.path),
                    "http.status_code": status,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
            request_id_var.reset(token)


class Timer:
    """``with Timer() as t: ...; t.ms``"""

    def __enter__(self):
        self._start = time.perf_counter()
        self.ms = 0.0
        return self

    def __exit__(self, *exc):
        self.ms = round((time.perf_counter() - self._start) * 1000, 1)
        return False

"""Structured JSON logging and per-request correlation ID context."""
import contextvars
import json
import logging
import sys
from datetime import UTC, datetime

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")


class JsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON with timestamp, level, logger, request_id, and message."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": request_id_var.get("-"),
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    numeric = getattr(logging, level.upper(), logging.INFO)
    app_logger = logging.getLogger("tableturn")
    app_logger.disabled = False
    for name in ("tableturn.events", "tableturn.errors", "tableturn.seed"):
        logging.getLogger(name).disabled = False
    app_logger.setLevel(numeric)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    app_logger.handlers = [handler]
    app_logger.propagate = True
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)

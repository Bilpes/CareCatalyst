"""Structured JSON logging (stdout + rotating file volume).

OpenTelemetry-compatible export is deferred by design (blueprint v1.1:
"structured logs first"); the JSON shape keeps fields machine-parseable for
the observability backend chosen later.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
from pathlib import Path

from apps.api.correlation import get_correlation_id


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "correlation_id": get_correlation_id(),
        }
        if record.exc_info and record.exc_info[0] is not None:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def setup_logging(log_dir: str, *, level: int = logging.INFO) -> None:
    root = logging.getLogger()
    root.setLevel(level)
    for handler in list(root.handlers):
        root.removeHandler(handler)

    stream = logging.StreamHandler()
    stream.setFormatter(JsonFormatter())
    root.addHandler(stream)

    try:
        path = Path(log_dir)
        path.mkdir(parents=True, exist_ok=True)
        rotating = logging.handlers.RotatingFileHandler(
            path / "app.log", maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8"
        )
        rotating.setFormatter(JsonFormatter())
        root.addHandler(rotating)
    except OSError as exc:  # unwritable volume must not stop the API
        root.warning("file logging disabled (log dir not writable): %s", exc)

    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)

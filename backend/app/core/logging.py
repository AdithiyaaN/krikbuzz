import json
import logging
import sys
from datetime import datetime, timezone


SAFE_EXTRA_FIELDS = {
    "active_match_subscriptions",
    "attempt",
    "error_code",
    "innings_id",
    "match_id",
    "max_attempts",
    "over_number",
    "status",
}


class JsonLogFormatter(logging.Formatter):
    """One JSON object per line without exception messages or request secrets."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception_type"] = record.exc_info[0].__name__ if record.exc_info[0] else "unknown"
        for field in SAFE_EXTRA_FIELDS:
            value = getattr(record, field, None)
            if isinstance(value, (str, int, float, bool)):
                payload[field] = value
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)

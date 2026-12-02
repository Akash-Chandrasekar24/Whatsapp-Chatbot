import logging
import re
import sys

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# (pattern, replacement), applied in order.
_MASKING_RULES: list[tuple[re.Pattern[str], str]] = [
    # "Authorization: Bearer <token>"
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer ***"),
    # JWTs (Microsoft access/id tokens): three base64url parts starting with "eyJ"
    (re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"), "***JWT***"),
    # key=value or "key": "value" for known secret field names
    (
        re.compile(
            r"(?i)(\"?(?:access_token|refresh_token|id_token|client_secret|api_key"
            r"|password|code_verifier|code)\"?\s*[:=]\s*\"?)[^\"\s,&}]+"
        ),
        r"\1***",
    ),
    # Email: keep first character and domain -> p***@gwcdata.ai
    (
        re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b"),
        r"\1***\2",
    ),
    # Phone numbers (10-15 digits): keep only the last 4 -> ******8639
    (re.compile(r"(?<!\d)\+?\d{6,11}(\d{4})(?!\d)"), r"******\1"),
]


def mask_sensitive(text: str) -> str:
    for pattern, replacement in _MASKING_RULES:
        text = pattern.sub(replacement, text)
    return text


class SensitiveDataFilter(logging.Filter):
    """Masks sensitive values in the final, formatted log message."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # malformed log call; let logging report it as usual
            return True
        masked = mask_sensitive(message)
        if masked != message:
            record.msg = masked
            record.args = None
        return True  # never drop the record, only change it


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT))
    handler.addFilter(SensitiveDataFilter())

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)

    # Uvicorn installs its own handlers; remove them so its logs go through
    # our handler (same format, same masking).
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True

    # These libraries log every request at INFO; only show warnings and errors.
    for noisy in ("sqlalchemy.engine", "httpx", "httpx2", "httpcore", "nemoguardrails"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    # Presidio warns about every non-English recognizer it skips at startup.
    logging.getLogger("presidio-analyzer").setLevel(logging.ERROR)

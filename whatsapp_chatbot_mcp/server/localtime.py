import os
from datetime import datetime
from zoneinfo import ZoneInfo

from fastmcp.exceptions import ToolError

TIMEZONE = ZoneInfo(os.getenv("CALENDAR_TIMEZONE", "Asia/Kolkata"))


def to_local(value: str) -> datetime:
    """Read 'YYYY-MM-DD' or 'YYYY-MM-DDTHH:MM' as local time (India by default)."""
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError as exc:
        raise ToolError(f"'{value}' is not a valid date or time. Use YYYY-MM-DDTHH:MM.") from exc
    return parsed.astimezone(TIMEZONE) if parsed.tzinfo else parsed.replace(tzinfo=TIMEZONE)


def format_local(value: str | None) -> str:
    """A Graph UTC timestamp as 'YYYY-MM-DD HH:MM IST'. Unreadable values are returned as they are."""
    if not value:
        return ""
    try:
        parsed = datetime.fromisoformat(value[:19] + "+00:00")
    except ValueError:
        return value
    return parsed.astimezone(TIMEZONE).strftime("%Y-%m-%d %H:%M %Z")

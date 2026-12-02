from datetime import UTC, timedelta
from typing import Any

from fastmcp.exceptions import ToolError

from server.graph import graph_post
from server.localtime import TIMEZONE, to_local
from server.validation import clean_emails, require_text

MAX_ATTENDEES = 20
MAX_HOURS = 24
MAX_SUBJECT = 200


async def create_event(
    subject: str,
    start: str,
    end: str,
    attendees: list[str] | None = None,
    location: str | None = None,
) -> dict[str, Any]:
    """Create a calendar event (start and end as YYYY-MM-DDTHH:MM in India time). Invites are sent to attendees."""
    subject = require_text(subject, "subject", MAX_SUBJECT)
    start_dt, end_dt = to_local(start), to_local(end)
    if end_dt <= start_dt:
        raise ToolError("end must be after start.")
    if end_dt - start_dt > timedelta(hours=MAX_HOURS):
        raise ToolError(f"An event can be at most {MAX_HOURS} hours long.")
    attendees = clean_emails(attendees, "attendees", MAX_ATTENDEES)

    body: dict[str, Any] = {
        "subject": subject,
        "start": {"dateTime": start_dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": "UTC"},
        "end": {"dateTime": end_dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": "UTC"},
        "attendees": [{"emailAddress": {"address": a}, "type": "required"} for a in attendees],
    }
    if location and location.strip():
        body["location"] = {"displayName": location.strip()}

    created = await graph_post("/me/events", body)
    pattern = "%Y-%m-%d %H:%M %Z"
    return {
        "id": created.get("id"),
        "subject": subject,
        "start": start_dt.astimezone(TIMEZONE).strftime(pattern),
        "end": end_dt.astimezone(TIMEZONE).strftime(pattern),
        "attendee_count": len(attendees),
    }

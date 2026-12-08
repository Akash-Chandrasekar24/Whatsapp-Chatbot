from datetime import UTC, datetime, timedelta
from typing import Any

from fastmcp.exceptions import ToolError

from server.graph import clamp_limit, graph_get
from server.localtime import TIMEZONE, to_local

MAX_DAYS = 31
EVENT_FIELDS = "id,subject,start,end,isAllDay,isCancelled,isOrganizer,location,organizer,attendees"
MAX_ATTENDEES = 10
# Graph's answer of an invitee -> plain words ("none" and "notResponded" both mean they have not answered yet)
RESPONSES = {"accepted": "accepted", "declined": "declined", "tentativelyAccepted": "tentative", "organizer": "organizer"}


def _bounds(start_date: str, end_date: str | None) -> tuple[datetime, datetime]:
    start = to_local(start_date)
    if end_date is None:  # no end given: the rest of the start day
        end = start.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    else:
        end = to_local(end_date)
        if len(end_date.strip()) <= 10:  # a plain date means that whole day
            end += timedelta(days=1)
    if end <= start:
        raise ToolError("end_date must not be before start_date.")
    if end - start > timedelta(days=MAX_DAYS):
        raise ToolError(f"Choose a range of at most {MAX_DAYS} days.")
    return start, end


def _graph_time(value: dict[str, Any]) -> datetime:
    """Graph returns UTC times like '2026-12-02T09:30:00.0000000' (we ask for UTC)."""
    return datetime.fromisoformat(value["dateTime"][:19]).replace(tzinfo=UTC)


def _format_event(event: dict[str, Any]) -> dict[str, Any]:
    start, end = _graph_time(event["start"]), _graph_time(event["end"])
    if event.get("isAllDay"):  # all-day events are dates, not times; Graph's end is the next midnight
        when = {"start": start.date().isoformat(), "end": (end - timedelta(days=1)).date().isoformat()}
    else:
        pattern = "%Y-%m-%d %H:%M %Z"
        when = {
            "start": start.astimezone(TIMEZONE).strftime(pattern),
            "end": end.astimezone(TIMEZONE).strftime(pattern),
        }
    attendees = [
        (a.get("emailAddress") or {}).get("name") or (a.get("emailAddress") or {}).get("address", "")
        for a in event.get("attendees") or []
    ]
    responses = [
        {
            "name": (a.get("emailAddress") or {}).get("name") or (a.get("emailAddress") or {}).get("address", ""),
            "response": RESPONSES.get((a.get("status") or {}).get("response"), "no response"),
        }
        for a in event.get("attendees") or []
    ]
    return {
        "id": event.get("id"),
        "subject": event.get("subject") or "(no title)",
        **when,
        "all_day": bool(event.get("isAllDay")),
        "location": (event.get("location") or {}).get("displayName") or "",
        "organizer": ((event.get("organizer") or {}).get("emailAddress") or {}).get("name", ""),
        "attendees": attendees[:MAX_ATTENDEES],
        "attendee_count": len(attendees),
        "attendee_responses": responses[:MAX_ATTENDEES],  # who accepted, declined or has not answered the invitation
    }


async def list_events(start_date: str, end_date: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    """List the employee's calendar events from start_date to end_date (YYYY-MM-DD, India time, end inclusive)."""
    start, end = _bounds(start_date, end_date)
    data = await graph_get(
        "/me/calendarView",
        {
            "startDateTime": start.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "endDateTime": end.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "$orderby": "start/dateTime",
            "$top": clamp_limit(limit),
            "$select": EVENT_FIELDS,
        },
        extra_headers={"Prefer": 'outlook.timezone="UTC"'},
    )
    return [_format_event(e) for e in data.get("value", []) if not e.get("isCancelled")]

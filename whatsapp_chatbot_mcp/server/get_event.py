from typing import Any
from urllib.parse import quote

from fastmcp.exceptions import ToolError

from server.graph import graph_get
from server.list_events import EVENT_FIELDS, _format_event

UTC_HEADER = {"Prefer": 'outlook.timezone="UTC"'}


def event_path(event_id: str) -> str:
    event_id = event_id.strip()
    if not event_id:
        raise ToolError("event_id must not be empty.")
    return f"/me/events/{quote(event_id, safe='')}"


async def fetch_event(event_id: str) -> dict[str, Any]:
    """The raw Graph event (times in UTC). A cancelled event is refused: there is nothing left to change."""
    event = await graph_get(event_path(event_id), {"$select": EVENT_FIELDS}, extra_headers=UTC_HEADER)
    if event.get("isCancelled"):
        raise ToolError("That meeting is already cancelled.")
    return event


async def get_event(event_id: str) -> dict[str, Any]:
    """Look up one calendar event by id (title, times, location, attendees, whether the employee organizes it).
    Used to show what a change or cancellation would affect."""
    event = await fetch_event(event_id)
    emails = [(a.get("emailAddress") or {}).get("address", "") for a in event.get("attendees") or []]
    return {**_format_event(event), "is_organizer": bool(event.get("isOrganizer")), "attendee_emails": emails}

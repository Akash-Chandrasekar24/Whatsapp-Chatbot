from datetime import UTC, datetime, timedelta
from typing import Any

from fastmcp.exceptions import ToolError

from server.create_event import MAX_ATTENDEES, MAX_HOURS, MAX_SUBJECT
from server.get_event import event_path, fetch_event
from server.graph import graph_patch
from server.localtime import TIMEZONE, to_local
from server.validation import clean_emails, require_text


def _utc(value: datetime) -> dict[str, str]:
    return {"dateTime": value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": "UTC"}


async def update_event(
    event_id: str,
    subject: str | None = None,
    start: str | None = None,
    end: str | None = None,
    location: str | None = None,
    add_attendees: list[str] | None = None,
    remove_attendees: list[str] | None = None,
) -> dict[str, Any]:
    """Change a calendar event the employee organizes: title, time (give start AND end, YYYY-MM-DDTHH:MM India
    time), location, add attendees, or remove attendees (give their names or emails). Only the fields given change. Attendees are notified by Outlook."""
    path = event_path(event_id)
    new_people = clean_emails(add_attendees, "add_attendees", MAX_ATTENDEES)
    if (start is None) != (end is None):
        raise ToolError("To change the time, give both start and end.")
    removals = [r.strip().lower() for r in remove_attendees or [] if r and r.strip()]
    if subject is None and start is None and location is None and not new_people and not removals:
        raise ToolError("Nothing to change: give a new subject, time, location or attendees.")

    event = await fetch_event(event_id)
    attendees = event.get("attendees") or []
    if not event.get("isOrganizer") and attendees:
        raise ToolError("You are not the organizer of this meeting, so you cannot change it.")

    body: dict[str, Any] = {}
    if subject is not None:
        body["subject"] = require_text(subject, "subject", MAX_SUBJECT)
    when: dict[str, str] = {}
    if start is not None and end is not None:
        start_dt, end_dt = to_local(start), to_local(end)
        if end_dt <= start_dt:
            raise ToolError("end must be after start.")
        if end_dt - start_dt > timedelta(hours=MAX_HOURS):
            raise ToolError(f"An event can be at most {MAX_HOURS} hours long.")
        body["start"], body["end"] = _utc(start_dt), _utc(end_dt)
        pattern = "%Y-%m-%d %H:%M %Z"
        when = {"start": start_dt.astimezone(TIMEZONE).strftime(pattern), "end": end_dt.astimezone(TIMEZONE).strftime(pattern)}
    if location is not None:
        body["location"] = {"displayName": location.strip()}
    if new_people or removals:
        kept = list(attendees)
        for r in removals:  # match by display name or email, exactly (case-insensitive)
            hit = [a for a in kept if r in ((a.get("emailAddress") or {}).get("address", "").lower(), (a.get("emailAddress") or {}).get("name", "").lower())]
            if not hit:
                raise ToolError(f'"{r}" is not on this meeting, so I cannot remove them.')
            kept = [a for a in kept if a not in hit]
        have = {(a.get("emailAddress") or {}).get("address", "").lower() for a in kept}
        added = [{"emailAddress": {"address": p}, "type": "required"} for p in new_people if p.lower() not in have]
        if len(kept) + len(added) > MAX_ATTENDEES:
            raise ToolError(f"A meeting can have at most {MAX_ATTENDEES} attendees.")
        body["attendees"] = kept + added  # Graph replaces the whole list, so send everyone who stays

    updated = await graph_patch(path, body)
    return {"id": updated.get("id") or event_id, "changed": sorted(body), **when}

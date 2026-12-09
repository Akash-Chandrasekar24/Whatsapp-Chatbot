import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from app.core.config import settings
from app.core.exceptions import McpError
from app.integrations import mcp_client
from app.schemas.actions import (
    CalendarEventCancelDraft,
    CalendarEventDraft,
    CalendarEventUpdateDraft,
    EmailDraft,
    TeamsMessageDraft,
)
from app.schemas.agent import ToolSpec

Preview = Callable[[Any, dict[str, Any]], str]  # (draft, extra details we looked up) -> text for the employee
Enrich = Callable[[Any, str], Awaitable[dict[str, Any]]]  # (draft, access token) -> extra details


@dataclass(frozen=True)
class ActionType:
    """A change the employee must confirm. To add one: a draft model, a preview, a done-message, and one entry below."""

    key: str  # saved in pending_actions.action_type
    propose_tool: str  # the local tool the model calls: it only saves a draft
    mcp_tool: str  # the MCP tool OUR code runs after CONFIRM (never offered to the model)
    draft: type[BaseModel]
    description: str
    preview: Preview
    done: Callable[[dict[str, Any]], str]  # saved payload -> success message
    failed: str  # "create the event", used in "Sorry, I couldn't create the event"
    enrich: Enrich | None = None  # look up something the employee must see before confirming

    @property
    def tool(self) -> ToolSpec:
        return ToolSpec(name=self.propose_tool, description=self.description, source="local")

    def mcp_arguments(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Only the draft's own fields go to the MCP tool (not the extra details used for the preview)."""
        return {name: payload[name] for name in self.draft.model_fields if name in payload}


def _who(addresses: list[str], extra: dict[str, Any]) -> str:
    """'Chandru Pugalendhi <chandrup0718@outlook.com>' for people in the directory, the plain address otherwise."""
    names = extra.get("names") or {}
    return ", ".join(f"{names[a]} <{a}>" if a in names else a for a in addresses)


def _names_only(payload: dict[str, Any], keys: tuple[str, ...]) -> str:
    """Short list of the people in a saved draft, for the 'Done' message."""
    names = payload.get("names") or {}
    people = [names.get(a, a) for key in keys for a in payload.get(key) or []]
    return ", ".join(people[:3]) + (f" and {len(people) - 3} more" if len(people) > 3 else "")


def _valid_for() -> str:
    return f"(Valid for {settings.action_confirmation_minutes} minutes.)"


# ---------- Calendar event ----------
async def _conflicts(token: str, start: datetime, end: datetime, ignore_id: str | None = None) -> list[dict[str, str]] | None:
    """The employee's meetings that overlap start-end (None = the calendar could not be checked).
    A failed check never blocks the draft: the preview says the check did not happen."""
    arguments = {"start_date": start.strftime("%Y-%m-%d"), "end_date": end.strftime("%Y-%m-%d"), "limit": 50}
    try:
        text = await mcp_client.call_tool(settings.microsoft_mcp_url, token, "list_events", arguments)
        data = json.loads(text) if text.strip() else []  # a day with no meetings comes back empty
    except (McpError, ValueError):
        return None
    found = []
    for event in data.get("result", []) if isinstance(data, dict) else data:
        if event.get("all_day") or event.get("id") == ignore_id:
            continue
        try:
            begins = datetime.strptime(event["start"][:16], "%Y-%m-%d %H:%M")
            ends = datetime.strptime(event["end"][:16], "%Y-%m-%d %H:%M")
        except (KeyError, ValueError, TypeError):
            continue
        if begins < end and ends > start:
            found.append({"subject": event.get("subject") or "(no title)", "start": event["start"][11:16], "end": event["end"][11:16]})
    return found


def _clash_lines(extra: dict[str, Any]) -> list[str]:
    if "conflicts" not in extra:
        return []
    conflicts = extra["conflicts"]
    if conflicts is None:
        return ["(I could not check your calendar for clashes.)"]
    if not conflicts:
        return ["Your calendar is free at that time."]
    lines = ["WARNING: you already have a meeting at that time:"]
    lines += [f"- {c['subject']} ({c['start']} - {c['end']})" for c in conflicts]
    return lines + ["Confirm to book it anyway, or Cancel and pick another time."]


async def _event_create_enrich(draft: CalendarEventDraft, token: str) -> dict[str, Any]:
    return {"conflicts": await _conflicts(token, draft.start, draft.end)}


def _event_preview(draft: CalendarEventDraft, extra: dict[str, Any]) -> str:
    lines = [
        "Please review this event:",
        f"Title: {draft.subject}",
        f"When: {draft.start.strftime('%a %d %b %Y')}, {draft.start.strftime('%H:%M')} - "
        f"{draft.end.strftime('%H:%M')} ({settings.timezone})",
    ]
    if draft.location:
        lines.append(f"Location: {draft.location}")
    if draft.attendees:
        lines.append(f"Invitations will be sent to: {_who(draft.attendees, extra)}")
    else:
        lines.append("Attendees: none (only on your calendar)")
    lines += _clash_lines(extra)
    lines.append(_valid_for())
    return "\n".join(lines)


def _event_done(payload: dict[str, Any]) -> str:
    when = datetime.fromisoformat(payload["start"]).strftime("%a %d %b %Y, %H:%M")
    message = f'Done. "{payload["subject"]}" is on your calendar for {when} ({settings.timezone}).'
    if payload.get("attendees"):
        message += f" Invitations were sent to {_names_only(payload, ('attendees',))}."
    return message


# ---------- Change or cancel an existing event ----------
async def _event_enrich(draft: Any, token: str) -> dict[str, Any]:
    """Look the event up, so the preview shows the real meeting (not what the model claims) and a meeting the
    employee does not organize is refused now, not after they confirm."""
    text = await mcp_client.call_tool(settings.microsoft_mcp_url, token, "get_event", {"event_id": draft.event_id})
    try:
        event = json.loads(text)
    except ValueError as exc:
        raise McpError("The event lookup returned an unreadable answer.") from exc
    if not event.get("is_organizer"):
        raise McpError("you are not the organizer of this meeting, so you cannot change or cancel it")
    keys = ("subject", "start", "end", "location", "attendees", "attendee_count")
    return {"current": {key: event.get(key) for key in keys}}


async def _event_update_enrich(draft: CalendarEventUpdateDraft, token: str) -> dict[str, Any]:
    extra = await _event_enrich(draft, token)
    if draft.start and draft.end:  # moved: is the new time free? (the meeting itself does not count)
        extra["conflicts"] = await _conflicts(token, draft.start, draft.end, ignore_id=draft.event_id)
    return extra


def _range(current: dict[str, Any]) -> str:
    return f"{current.get('start', '?')} - {str(current.get('end', '?')).split(' ', 1)[-1]}"


def _notice(current: dict[str, Any], extra_people: int, what: str) -> str:
    count = max(0, int(current.get("attendee_count") or 0) + extra_people)
    return f"{count} attendee(s) will be sent {what}." if count else "No one else is on this meeting, so no one is notified."


def _event_update_preview(draft: CalendarEventUpdateDraft, extra: dict[str, Any]) -> str:
    current = extra.get("current") or {}
    lines = ["Please review this change to your meeting:", f"Meeting: {current.get('subject')} ({_range(current)})"]
    if draft.subject:
        lines.append(f"Title: {current.get('subject')} -> {draft.subject}")
    if draft.start and draft.end:
        new = f"{draft.start.strftime('%Y-%m-%d %H:%M')} - {draft.end.strftime('%H:%M')} ({settings.timezone})"
        lines.append(f"When: {_range(current)} -> {new}")
    if draft.location is not None:
        lines.append(f"Location: {current.get('location') or 'none'} -> {draft.location or 'none'}")
    if draft.add_attendees:
        lines.append(f"Adding: {_who(draft.add_attendees, extra)}")
    if draft.remove_attendees:
        lines.append(f"Removing: {', '.join(draft.remove_attendees)} (they get a cancellation notice)")
    lines += _clash_lines(extra)
    lines += [_notice(current, len(draft.add_attendees) - len(draft.remove_attendees), "an update"), _valid_for()]
    return "\n".join(lines)


def _event_update_done(payload: dict[str, Any]) -> str:
    current = payload.get("current") or {}
    message = f'Done. "{payload.get("subject") or current.get("subject")}" was updated.'
    if int(current.get("attendee_count") or 0) or payload.get("add_attendees") or payload.get("remove_attendees"):
        message += " The attendees were notified."
    return message


def _event_cancel_preview(draft: CalendarEventCancelDraft, extra: dict[str, Any]) -> str:
    current = extra.get("current") or {}
    lines = ["Please review this cancellation:", f"Meeting: {current.get('subject')}", f"When: {_range(current)}"]
    lines.append(_notice(current, 0, "a cancellation notice"))
    if draft.comment:
        lines.append(f"Your note to them: {draft.comment}")
    lines.append(_valid_for())
    return "\n".join(lines)


def _event_cancel_done(payload: dict[str, Any]) -> str:
    current = payload.get("current") or {}
    message = f'Done. "{current.get("subject")}" was cancelled.'
    if int(current.get("attendee_count") or 0):
        message += " The attendees were notified."
    return message


# ---------- Email ----------
def _email_preview(draft: EmailDraft, extra: dict[str, Any]) -> str:
    lines = ["Please review this email:", f"To: {_who(draft.to, extra)}"]
    if draft.cc:
        lines.append(f"Cc: {_who(draft.cc, extra)}")
    lines += [f"Subject: {draft.subject}", "-----", draft.body, "-----", _valid_for()]
    return "\n".join(lines)


def _email_done(payload: dict[str, Any]) -> str:
    return f'Done. Your email "{payload["subject"]}" was sent to {_names_only(payload, ("to", "cc"))}.'


# ---------- Teams message ----------
async def _teams_enrich(draft: TeamsMessageDraft, token: str) -> dict[str, Any]:
    """Ask Teams who is in the chat, so the preview shows the real recipient (not what the model claims)."""
    text = await mcp_client.call_tool(settings.microsoft_mcp_url, token, "get_chat", {"chat_id": draft.chat_id})
    try:
        chat = json.loads(text)
    except ValueError as exc:
        raise McpError("The chat lookup returned an unreadable answer.") from exc
    return {"chat_name": chat.get("name") or "(chat)", "chat_members": chat.get("members") or []}


def _teams_preview(draft: TeamsMessageDraft, extra: dict[str, Any]) -> str:
    people = ", ".join(extra.get("chat_members") or [])
    to = extra.get("chat_name", "(chat)") + (f" ({people})" if people and people != extra.get("chat_name") else "")
    return "\n".join(["Please review this Teams message:", f"To: {to}", "-----", draft.message, "-----", _valid_for()])


def _teams_done(payload: dict[str, Any]) -> str:
    return f"Done. Your message was sent to {payload.get('chat_name', 'the chat')}."


ACTIONS: dict[str, ActionType] = {
    spec.propose_tool: spec
    for spec in (
        ActionType(
            key="calendar_event",
            propose_tool="propose_calendar_event",
            mcp_tool="create_event",
            draft=CalendarEventDraft,
            description="Saves a calendar event draft for the employee to confirm. Creates nothing.",
            preview=_event_preview,
            done=_event_done,
            failed="create the event",
            enrich=_event_create_enrich,
        ),
        ActionType(
            key="calendar_event_update",
            propose_tool="propose_calendar_event_update",
            mcp_tool="update_event",
            draft=CalendarEventUpdateDraft,
            description="Saves a change to an existing calendar event for the employee to confirm. Changes nothing.",
            preview=_event_update_preview,
            done=_event_update_done,
            failed="update the meeting",
            enrich=_event_update_enrich,
        ),
        ActionType(
            key="calendar_event_cancel",
            propose_tool="propose_calendar_event_cancel",
            mcp_tool="cancel_event",
            draft=CalendarEventCancelDraft,
            description="Saves the cancellation of an existing calendar event for the employee to confirm. Cancels nothing.",
            preview=_event_cancel_preview,
            done=_event_cancel_done,
            failed="cancel the meeting",
            enrich=_event_enrich,
        ),
        ActionType(
            key="email",
            propose_tool="propose_email",
            mcp_tool="send_email",
            draft=EmailDraft,
            description="Saves an email draft for the employee to confirm. Sends nothing.",
            preview=_email_preview,
            done=_email_done,
            failed="send the email",
        ),
        ActionType(
            key="teams_message",
            propose_tool="propose_teams_message",
            mcp_tool="send_chat_message",
            draft=TeamsMessageDraft,
            description="Saves a Teams message draft for the employee to confirm. Sends nothing.",
            preview=_teams_preview,
            done=_teams_done,
            failed="send the message",
            enrich=_teams_enrich,
        ),
    )
}
BY_KEY: dict[str, ActionType] = {spec.key: spec for spec in ACTIONS.values()}

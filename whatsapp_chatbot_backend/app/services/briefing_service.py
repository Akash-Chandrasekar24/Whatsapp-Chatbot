"""The daily morning briefing: today's meetings and unread Teams chats, sent to each employee on WhatsApp.

A background loop checks once a minute. From BRIEFING_TIME it sends each connected employee one briefing a day
(weekdays only by default). An employee can turn it off by writing "stop briefing" (and on with "start briefing").
"""

import asyncio
import json
import logging
import re
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.core.config import settings
from app.core.exceptions import McpError, MicrosoftAuthError, WhatsAppError
from app.db.session import SessionLocal, engine
from app.integrations import mcp_client
from app.models import BriefingState, Employee
from app.services import event_service, oauth_service

logger = logging.getLogger(__name__)

TICK_SECONDS = 60
MAX_MEETINGS = 8
MAX_CHATS = 5
STOP_WORDS = {"stop briefing", "stop the briefing", "stop daily briefing", "briefing off"}
START_WORDS = {"start briefing", "start the briefing", "start daily briefing", "briefing on"}
OPT_OUT_HINT = 'Reply "stop briefing" to turn this off.'


async def ensure_table() -> None:
    async with engine.begin() as connection:  # new table: created here so nobody has to run init_db
        await connection.run_sync(BriefingState.__table__.create, checkfirst=True)


def command(text: str) -> str | None:
    """'stop' or 'start' when the whole message is that command (only while the briefing is switched on)."""
    if not settings.briefing_enabled:
        return None
    words = re.sub(r"[^a-z ]", "", text.lower()).strip()
    return "stop" if words in STOP_WORDS else "start" if words in START_WORDS else None


async def set_opted_out(db, employee_id: int, opted_out: bool) -> str:
    statement = insert(BriefingState).values(employee_id=employee_id, opted_out=opted_out)
    await db.execute(statement.on_conflict_do_update(index_elements=[BriefingState.employee_id], set_={"opted_out": opted_out}))
    await db.commit()
    if opted_out:
        return 'Done. No more daily briefings. Write "start briefing" any time to get them again.'
    return f"Done. You will get the daily briefing at {settings.briefing_time} on working days."


# ---------- what goes in the message ----------
async def _meetings(token: str, today: date) -> list[str]:
    arguments = {"start_date": today.isoformat(), "end_date": today.isoformat(), "limit": 50}
    text = await mcp_client.call_tool(settings.microsoft_mcp_url, token, "list_events", arguments)
    events = json.loads(text) if text.strip() else []  # a day with no meetings comes back empty
    lines = []
    for e in events:
        names = [n for n in e.get("attendees") or [] if n]
        with_ = f" (with {', '.join(names[:3])}{' +' + str(e['attendee_count'] - 3) if e.get('attendee_count', 0) > 3 else ''})" if names else ""
        when = "All day" if e.get("all_day") else f"{e['start'][11:16]}-{e['end'][11:16]}"
        lines.append(f"{when}  {e.get('subject') or '(no title)'}{with_}")
    return lines


async def _unread_chats(token: str) -> list[str] | None:
    """Unread Teams chats, or None when Teams is not set up (no Chat.Read permission): then the section is left out."""
    if not any(scope.startswith("Chat.") for scope in settings.microsoft_scopes.split()):
        return None
    try:
        text = await mcp_client.call_tool(settings.microsoft_mcp_url, token, "list_unread_chats", {"limit": 20})
        chats = json.loads(text) if text.strip() else []
    except (McpError, ValueError):
        return None
    return [f'{c["chat"]} - {c["from"]}: "{c["preview"]}"' for c in chats]


async def build(db, employee: Employee) -> dict[str, Any] | None:
    """The briefing for one employee, or None if they have not connected Microsoft."""
    try:
        token = await oauth_service.get_valid_access_token(db, employee.employee_id)
    except MicrosoftAuthError:
        return None
    if token is None:
        return None
    today = datetime.now(ZoneInfo(settings.timezone)).date()
    meetings = await _meetings(token, today)
    chats = await _unread_chats(token)

    text = [f"Good morning, {employee.first_name}!", f"*{today.strftime('%A %d %B')}*", ""]
    if meetings:
        shown = meetings[:MAX_MEETINGS]
        text += [f"*Meetings today ({len(meetings)})*", *[f"- {m}" for m in shown]]
        if len(meetings) > MAX_MEETINGS:
            text.append(f"- and {len(meetings) - MAX_MEETINGS} more")
    else:
        text.append("*Meetings today*: none. Your calendar is clear.")
    if chats is not None:
        text.append("")
        if chats:
            text += [f"*Unread Teams chats ({len(chats)})*", *[f"- {c}" for c in chats[:MAX_CHATS]]]
            if len(chats) > MAX_CHATS:
                text.append(f"- and {len(chats) - MAX_CHATS} more")
        else:
            text.append("*Unread Teams chats*: none.")
    text += ["", OPT_OUT_HINT]
    return {"text": "\n".join(text), "meetings": len(meetings), "chats": None if chats is None else len(chats)}


# ---------- sending ----------
def _one_line(text: str) -> str:
    """Template variables cannot hold line breaks."""
    return re.sub(r"\s*\n+\s*", " | ", text.replace("*", "")).strip(" |")


async def _send(runtime, employee: Employee, briefing: dict[str, Any]) -> str:
    if settings.briefing_template_name:
        body = briefing["text"].split("\n\n", 1)[1].rsplit("\n\n", 1)[0]  # the lists, without greeting and hint
        await runtime.whatsapp.send_template(
            employee.phone_number, settings.briefing_template_name, settings.briefing_template_language,
            [employee.first_name, _one_line(body)[:900]],
        )
        return "template"
    await runtime.whatsapp.send_text(employee.phone_number, briefing["text"])  # only reaches people who wrote in the last 24 h
    return "text"


async def _claim(db, employee_id: int, today: date) -> bool:
    """Mark today as taken for this employee. False if another run (or an earlier cycle) already did."""
    statement = insert(BriefingState).values(employee_id=employee_id, last_sent_on=today, last_status="sending")
    statement = statement.on_conflict_do_update(
        index_elements=[BriefingState.employee_id],
        set_={"last_sent_on": today, "last_status": "sending"},
        where=BriefingState.last_sent_on.is_distinct_from(today),
    ).returning(BriefingState.employee_id)
    claimed = (await db.execute(statement)).first() is not None
    await db.commit()
    return claimed


async def _finish(db, employee_id: int, status: str) -> None:
    await db.execute(
        BriefingState.__table__.update().where(BriefingState.employee_id == employee_id).values(last_status=status)
    )
    await db.commit()


async def send_one(runtime, db, employee: Employee) -> str:
    """Build and send one briefing. Returns the status that is saved for today."""
    try:
        briefing = await build(db, employee)
        if briefing is None:
            return "skipped_not_connected"
        mode = await _send(runtime, employee, briefing)
    except (McpError, ValueError):
        status, detail = "failed", {"reason": "could not read the calendar"}
    except WhatsAppError as exc:
        status, detail = "failed", {"reason": str(exc)[:200]}
    else:
        await event_service.log_event(
            db, "briefing_sent", employee_id=employee.employee_id,
            details={"meetings": briefing["meetings"], "unread_chats": briefing["chats"], "mode": mode},
        )
        return "sent"
    await event_service.log_event(db, "briefing_failed", "failure", employee.employee_id, detail)
    return status


async def _tick(runtime) -> None:
    now = datetime.now(ZoneInfo(settings.timezone))
    if settings.briefing_weekdays_only and now.weekday() >= 5:
        return
    hour, minute = map(int, settings.briefing_time.split(":"))
    opens = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if not opens <= now < opens + timedelta(hours=settings.briefing_window_hours):
        return
    async with SessionLocal() as db:
        due = (
            await db.execute(
                select(Employee)
                .outerjoin(BriefingState, BriefingState.employee_id == Employee.employee_id)
                .where(
                    Employee.is_active.is_(True),
                    Employee.phone_number.is_not(None),
                    BriefingState.opted_out.is_not(True),
                    BriefingState.last_sent_on.is_distinct_from(now.date()),
                )
            )
        ).scalars().all()
        for employee in due:
            if not await _claim(db, employee.employee_id, now.date()):
                continue
            status = await send_one(runtime, db, employee)
            await _finish(db, employee.employee_id, status)
            await asyncio.sleep(0.5)  # ponytail: one at a time; a queue or a few workers if there are hundreds of employees


async def briefing_loop(runtime) -> None:
    """Runs for the life of the app when BRIEFING_ENABLED is on."""
    if runtime.whatsapp is None:
        logger.warning("Daily briefing is on but WhatsApp is not configured; briefings are off")
        return
    logger.info("Daily briefing on: %s %s, %s", settings.briefing_time, settings.timezone,
                "weekdays" if settings.briefing_weekdays_only else "every day")
    while True:
        try:
            await _tick(runtime)
        except Exception:
            logger.exception("Briefing cycle failed")
        await asyncio.sleep(TICK_SECONDS)

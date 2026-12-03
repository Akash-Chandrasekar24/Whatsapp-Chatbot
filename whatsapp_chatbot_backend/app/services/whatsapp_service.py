import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from weakref import WeakValueDictionary

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.runtime import AgentRuntime
from app.core.config import settings
from app.core import audit_context, progress
from app.core.exceptions import WhatsAppError
from app.core.rate_limit import sender_rate_limiter
from app.db.session import SessionLocal
from app.integrations.whatsapp_client import WhatsAppClient
from app.schemas.chat import MAX_MESSAGE_LENGTH, ChatRequest
from app.services import webhook_event_service
from app.services.chat_service import RATE_LIMIT_REPLY, ChatError, answer_message
from app.services.summary_service import compact_if_needed

logger = logging.getLogger(__name__)

REACTIONS = {"seen": "👀", "search": "🔍", "done": "✅"}

TEXT_ONLY_REPLY ="Sorry, I can only read text messages for now."
TOO_LONG_REPLY = f"Your message is too long. Please keep it under {MAX_MESSAGE_LENGTH} characters."

# Agent errors: the employee got an apology instead of an answer, so the message counts as failed.
AGENT_FAILURES = {"timeout", "domo_error", "unexpected_error"}

# Button messages: WhatsApp allows at most 1024 characters in their body (normal text allows 4096).
BODY_LIMIT = 1024
LINK_LABEL = "Sign in to Microsoft"  # at most 20 characters
LINK_HINT = f"Tap the button to sign in to Microsoft. The link works for {settings.oauth_state_ttl_minutes} minutes."
CONFIRM_HINT = "Do you want to go ahead?"
BUTTON_ID = re.compile(r"^(confirm|cancel):(\d+)$")  # the id we put on each button, e.g. "confirm:42"

# One lock per sender, so a person's messages are answered in order (e.g. a CONFIRM never
# overtakes the request before it). Unused locks are dropped automatically.
_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


@dataclass
class Reply:
    text: str | None  # None = send nothing
    employee_id: int | None = None
    note: str | None = None  # short reason saved in webhook_events
    answered: bool = False  # the agent produced the text
    link_url: str | None = None  # sent as a sign-in button
    action_id: int | None = None  # sent with Confirm / Cancel buttons for this saved draft


def _lock_for(sender: str) -> asyncio.Lock:
    lock = _locks.get(sender)
    if lock is None:
        lock = _locks[sender] = asyncio.Lock()
    return lock


async def handle_incoming(
    runtime: AgentRuntime, sender: str, message_id: str, text: str | None, button_id: str | None = None
) -> None:
    """Answer one WhatsApp message (typed text, or a button tap) and send the reply. Runs in the background."""
    async with _lock_for(sender):
        async with SessionLocal() as db:
            reacted: set[str] = set()

            async def on_activity(kind: str) -> None:  # the agent says what it is doing; each emoji goes once
                if kind not in reacted:
                    reacted.add(kind)
                    await _react(runtime.whatsapp, sender, message_id, kind)

            token = progress.on_activity.set(on_activity)
            request = audit_context.request_id.set(message_id)  # ties every MCP call to this message
            try:
                reply = await _build_reply(runtime, db, sender, message_id, text, button_id)
            finally:
                progress.on_activity.reset(token)
                audit_context.request_id.reset(request)
            status, note = ("failed" if reply.note in AGENT_FAILURES else "done"), reply.note
            if reply.text is not None:  # None = stay silent (sender already warned)
                try:
                    await _deliver(runtime.whatsapp, sender, reply)
                except WhatsAppError:
                    logger.exception("Could not send the WhatsApp reply")
                    status, note = "failed", "send_failed"
            if status == "done" and reply.text is not None and reply.note != "rate_limited":
                await _react(runtime.whatsapp, sender, message_id, "done")
            await webhook_event_service.finish_message(db, message_id, status, reply.employee_id, note)

        if reply.answered:
            await compact_if_needed(runtime.domo, runtime.detector, reply.employee_id)


async def _react(whatsapp: WhatsAppClient, to: str, message_id: str, kind: str) -> None:
    """Emoji reaction on the employee's message. Best effort: a failure is logged, never stops the answer."""
    if not settings.whatsapp_reactions:
        return
    try:
        await whatsapp.react(to, message_id, REACTIONS[kind])
    except WhatsAppError as exc:
        logger.warning("Could not react (%s): %s", kind, exc)


async def _acknowledge(whatsapp: WhatsAppClient, to: str, message_id: str) -> None:
    """Blue ticks, "typing…" and 👀 straight away, so the employee knows the message arrived."""
    try:
        await whatsapp.mark_read_typing(message_id)
    except WhatsAppError as exc:
        logger.warning("Could not show the typing indicator: %s", exc)
    await _react(whatsapp, to, message_id, "seen")


async def _build_reply(
    runtime: AgentRuntime, db: AsyncSession, sender: str, message_id: str, text: str | None, button_id: str | None
) -> Reply:
    # First check, before any lookup: a sender over the limit costs us almost nothing.
    if not sender_rate_limiter.allow(sender):
        warning = RATE_LIMIT_REPLY if sender_rate_limiter.should_warn(sender) else None
        return Reply(warning, note="rate_limited")
    await _acknowledge(runtime.whatsapp, sender, message_id)  # after the limit check, so spam costs no API calls

    action_id = None
    if button_id is not None:  # a tap on Confirm / Cancel: handled like the typed word, for that exact draft
        tapped = BUTTON_ID.match(button_id)
        if tapped is None:
            return Reply(TEXT_ONLY_REPLY, note="unsupported_type")
        text, action_id = tapped.group(1).upper(), int(tapped.group(2))
    elif text is None:
        return Reply(TEXT_ONLY_REPLY, note="unsupported_type")

    try:
        request = ChatRequest(phone_number=sender, message=text)
    except ValidationError:
        return Reply(TOO_LONG_REPLY, note="invalid_message")
    try:
        result = await answer_message(runtime, db, request.phone_number, request.message, action_id)
    except ChatError as exc:
        return Reply(exc.message, exc.employee_id, exc.reason)
    agent = result.reply
    return Reply(
        agent.text,
        result.employee_id,
        "blocked_by_guardrail" if agent.blocked else None,
        answered=not agent.blocked,
        link_url=agent.link_url,
        action_id=agent.action_id,
    )


async def _deliver(whatsapp: WhatsAppClient, to: str, reply: Reply) -> None:
    """Send the reply: as buttons when there is a link or a draft to confirm, otherwise as plain text."""
    if reply.action_id is not None:
        buttons = [(f"confirm:{reply.action_id}", "Confirm"), (f"cancel:{reply.action_id}", "Cancel")]
        await _send_interactive(
            whatsapp, to, reply.text, CONFIRM_HINT,
            send=lambda body: whatsapp.send_buttons(to, body, buttons),
            fallback="Reply CONFIRM or CANCEL.",
        )
    elif reply.link_url:
        await _send_interactive(
            whatsapp, to, reply.text, LINK_HINT,
            send=lambda body: whatsapp.send_link_button(to, body, LINK_LABEL, reply.link_url),
            fallback=f"Sign in to Microsoft (this link works for {settings.oauth_state_ttl_minutes} minutes):\n{reply.link_url}",
        )
    else:
        await whatsapp.send_text(to, reply.text)


async def _send_interactive(
    whatsapp: WhatsAppClient,
    to: str,
    text: str,
    short_body: str,
    *,
    send: Callable[[str], Awaitable[None]],
    fallback: str,
) -> None:
    """Send `text` with a button message. If the text is too long for one, it goes first as normal text.

    If WhatsApp rejects the button message, the same information is sent as plain text, so nothing is lost.
    """
    text_already_sent = False
    try:
        body = text
        if len(text) > BODY_LIMIT:
            await whatsapp.send_text(to, text)
            text_already_sent = True
            body = short_body
        await send(body)
    except WhatsAppError:
        logger.warning("WhatsApp rejected the button message; sending plain text instead", exc_info=True)
        await whatsapp.send_text(to, fallback if text_already_sent else f"{text}\n\n{fallback}")

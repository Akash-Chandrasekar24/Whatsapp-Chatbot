import asyncio
import logging
from dataclasses import dataclass
from weakref import WeakValueDictionary

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.runtime import AgentRuntime
from app.core.exceptions import WhatsAppError
from app.core.rate_limit import sender_rate_limiter
from app.db.session import SessionLocal
from app.schemas.chat import MAX_MESSAGE_LENGTH, ChatRequest
from app.services import webhook_event_service
from app.services.chat_service import RATE_LIMIT_REPLY, ChatError, answer_message
from app.services.summary_service import compact_if_needed

logger = logging.getLogger(__name__)

TEXT_ONLY_REPLY = "Sorry, I can only read text messages for now."
TOO_LONG_REPLY = f"Your message is too long. Please keep it under {MAX_MESSAGE_LENGTH} characters."

# Agent errors: the employee got an apology instead of an answer, so the message counts as failed.
AGENT_FAILURES = {"timeout", "domo_error", "unexpected_error"}

# One lock per sender, so a person's messages are answered in order (e.g. a CONFIRM never
# overtakes the request before it). Unused locks are dropped automatically.
_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


@dataclass
class Reply:
    text: str | None  # None = send nothing
    employee_id: int | None = None
    note: str | None = None  # short reason saved in webhook_events
    answered: bool = False  # the agent produced the text


def _lock_for(sender: str) -> asyncio.Lock:
    lock = _locks.get(sender)
    if lock is None:
        lock = _locks[sender] = asyncio.Lock()
    return lock


async def handle_incoming(runtime: AgentRuntime, sender: str, message_id: str, text: str | None) -> None:
    """Answer one WhatsApp message and send the reply. Runs in the background after the webhook returned 200."""
    async with _lock_for(sender):
        async with SessionLocal() as db:
            reply = await _build_reply(runtime, db, sender, text)
            status, note = ("failed" if reply.note in AGENT_FAILURES else "done"), reply.note
            if reply.text is not None:  # None = stay silent (sender already warned)
                try:
                    await runtime.whatsapp.send_text(sender, reply.text)
                except WhatsAppError:
                    logger.exception("Could not send the WhatsApp reply")
                    status, note = "failed", "send_failed"
            await webhook_event_service.finish_message(db, message_id, status, reply.employee_id, note)

        if reply.answered:
            await compact_if_needed(runtime.domo, runtime.detector, reply.employee_id)


async def _build_reply(runtime: AgentRuntime, db: AsyncSession, sender: str, text: str | None) -> Reply:
    # First check, before any lookup: a sender over the limit costs us almost nothing.
    if not sender_rate_limiter.allow(sender):
        warning = RATE_LIMIT_REPLY if sender_rate_limiter.should_warn(sender) else None
        return Reply(warning, note="rate_limited")
    if text is None:
        return Reply(TEXT_ONLY_REPLY, note="unsupported_type")
    try:
        request = ChatRequest(phone_number=sender, message=text)
    except ValidationError:
        return Reply(TOO_LONG_REPLY, note="invalid_message")
    try:
        result = await answer_message(runtime, db, request.phone_number, request.message)
    except ChatError as exc:
        return Reply(exc.message, exc.employee_id, exc.reason)
    note = "blocked_by_guardrail" if result.blocked else None
    return Reply(result.reply, result.employee_id, note, answered=not result.blocked)

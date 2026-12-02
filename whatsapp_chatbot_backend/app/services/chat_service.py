import asyncio
import logging
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph import run_agent
from app.agent.runtime import AgentRuntime
from app.core.config import settings
from app.core.exceptions import DomoError
from app.schemas.reply import AgentReply
from app.services import employee_service, event_service

logger = logging.getLogger(__name__)

NOT_REGISTERED_REPLY = (
    "Sorry, this number isn't registered with our organization, so I can't help. "
    "If you think this is a mistake, please contact your administrator."
)
INACTIVE_REPLY = "Sorry, your account is not active, so I can't help right now. Please contact your administrator."
RATE_LIMIT_REPLY = "You're sending messages too quickly. Please wait a minute and try again."


class ChatError(Exception):
    """A message that could not be answered. `message` is safe to show the employee."""

    def __init__(self, message: str, reason: str, employee_id: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.reason = reason  # short code for the audit trail, e.g. "unknown_phone"
        self.employee_id = employee_id


@dataclass
class ChatResult:
    reply: AgentReply
    employee_id: int


async def answer_message(
    runtime: AgentRuntime, db: AsyncSession, phone_number: str, message: str, button_action_id: int | None = None
) -> ChatResult:
    """Checks before the agent (employee exists and is active), then runs it."""
    employee = await employee_service.get_employee_by_phone(db, phone_number)
    if employee is None:
        await event_service.log_event(
            db, "chat_rejected", "failure", details={"reason": "unknown_phone", "phone_last4": phone_number[-4:]}
        )
        raise ChatError(NOT_REGISTERED_REPLY, "unknown_phone")

    # Plain values, so nothing depends on the ORM object after a commit or rollback.
    employee_id, email, is_active = employee.employee_id, employee.email, employee.is_active

    if not is_active:
        await event_service.log_event(db, "chat_rejected", "failure", employee_id, {"reason": "inactive"})
        raise ChatError(INACTIVE_REPLY, "inactive", employee_id)

    try:
        async with asyncio.timeout(settings.agent_request_timeout_seconds):
            reply = await run_agent(runtime, db, employee_id, email, message, button_action_id)
    except TimeoutError:
        await _record_failure(db, employee_id, "timeout")
        raise ChatError("The request took too long. Please try again.", "timeout", employee_id)
    except DomoError:
        await _record_failure(db, employee_id, "domo_error")
        raise ChatError("The AI service is unavailable. Please try again.", "domo_error", employee_id)
    except Exception:
        logger.exception("Agent failed (employee %s)", employee_id)
        await _record_failure(db, employee_id, "unexpected_error")
        raise ChatError("Something went wrong. Please try again.", "unexpected_error", employee_id)

    return ChatResult(reply=reply, employee_id=employee_id)


async def _record_failure(db: AsyncSession, employee_id: int, reason: str) -> None:
    await db.rollback()  # the failed request may have left the session mid-transaction
    await event_service.log_event(db, "chat_failed", "failure", employee_id, {"reason": reason})

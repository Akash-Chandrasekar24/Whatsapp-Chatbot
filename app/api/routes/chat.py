import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph import run_agent
from app.agent.runtime import AgentRuntime
from app.api.deps import get_runtime, require_api_key
from app.core.config import settings
from app.core.exceptions import DomoError
from app.core.rate_limit import chat_rate_limiter
from app.db.session import get_db
from app.schemas.chat import ChatRequest, ChatResponse
from app.services import employee_service, event_service
from app.services.summary_service import compact_if_needed

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Chat"], dependencies=[Depends(require_api_key)])


@router.post("/chat", response_model=ChatResponse)
async def chat(
    body: ChatRequest,
    background_tasks: BackgroundTasks,
    db: Annotated[AsyncSession, Depends(get_db)],
    runtime: Annotated[AgentRuntime, Depends(get_runtime)],
) -> ChatResponse:
    """Checks before the agent: employee exists, is active, is within the rate limit."""
    employee = await employee_service.get_employee_by_phone(db, body.phone_number)
    if employee is None:
        await event_service.log_event(
            db, "chat_rejected", "failure", details={"reason": "unknown_phone", "phone_last4": body.phone_number[-4:]}
        )
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This phone number is not registered.")

    # Plain values, so nothing depends on the ORM object after a commit or rollback.
    employee_id, email, is_active = employee.employee_id, employee.email, employee.is_active

    if not is_active:
        await event_service.log_event(db, "chat_rejected", "failure", employee_id, {"reason": "inactive"})
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This employee account is not active.")

    if not chat_rate_limiter.allow(str(employee_id)):
        logger.warning("Rate limit hit (employee %s)", employee_id)
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many messages. Please wait a moment.",
            headers={"Retry-After": str(chat_rate_limiter.retry_after(str(employee_id)))},
        )

    try:
        async with asyncio.timeout(settings.agent_request_timeout_seconds):
            reply = await run_agent(runtime, db, employee_id, email, body.message)
    except TimeoutError:
        await _record_failure(db, employee_id, "timeout")
        raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, "The request took too long. Please try again.")
    except DomoError:
        await _record_failure(db, employee_id, "domo_error")
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The AI service is unavailable. Please try again.")
    except Exception:
        logger.exception("Agent failed (employee %s)", employee_id)
        await _record_failure(db, employee_id, "unexpected_error")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Something went wrong. Please try again.")

    background_tasks.add_task(compact_if_needed, runtime.domo, runtime.detector, employee_id)
    return ChatResponse(reply=reply)


async def _record_failure(db: AsyncSession, employee_id: int, reason: str) -> None:
    await db.rollback()  # the failed request may have left the session mid-transaction
    await event_service.log_event(db, "chat_failed", "failure", employee_id, {"reason": reason})

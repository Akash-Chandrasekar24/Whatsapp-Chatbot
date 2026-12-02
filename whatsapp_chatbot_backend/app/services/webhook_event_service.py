import logging
from datetime import datetime

from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import WebhookEvent

logger = logging.getLogger(__name__)


async def claim_message(
    db: AsyncSession, message_id: str, sender_phone: str, message_type: str, sent_at: datetime | None
) -> bool:
    """Record a message id. False if it was already recorded (Meta re-sent it)."""
    statement = (
        insert(WebhookEvent)
        .values(
            message_id=message_id,
            sender_phone=sender_phone,
            message_type=message_type,
            sent_at=sent_at,
            status="received",
        )
        .on_conflict_do_nothing(index_elements=["message_id"])
        .returning(WebhookEvent.id)
    )
    result = await db.execute(statement)
    await db.commit()
    return result.scalar_one_or_none() is not None


async def finish_message(
    db: AsyncSession, message_id: str, status: str, employee_id: int | None = None, note: str | None = None
) -> None:
    """Mark a message done or failed, with the employee and a short reason."""
    try:
        await db.execute(
            update(WebhookEvent)
            .where(WebhookEvent.message_id == message_id)
            .values(status=status, employee_id=employee_id, note=note, completed_at=func.now())
        )
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("Could not update webhook event")

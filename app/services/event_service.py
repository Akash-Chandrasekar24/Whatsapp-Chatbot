import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event

logger = logging.getLogger(__name__)


async def log_event(
    db: AsyncSession,
    event_type: str,
    status: str = "success",
    employee_id: int | None = None,
    details: dict[str, Any] | None = None,
    duration_ms: int | None = None,
) -> None:
    """Write one audit record. Never put tokens, secrets or message text in `details`."""
    try:
        db.add(
            Event(
                employee_id=employee_id,
                event_type=event_type,
                status=status,
                details=details,
                duration_ms=duration_ms,
            )
        )
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("Could not write audit event '%s'", event_type)

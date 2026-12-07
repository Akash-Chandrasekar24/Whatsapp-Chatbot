from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ChatSummary, MessageHistory


@dataclass
class ChatContext:
    summary: str | None
    messages: list[MessageHistory]  # messages not yet covered by the summary, oldest first


async def get_context(db: AsyncSession, employee_id: int) -> ChatContext:
    """The summary of older messages plus every message after it."""
    summary = await db.scalar(select(ChatSummary).where(ChatSummary.employee_id == employee_id))
    query = select(MessageHistory).where(MessageHistory.employee_id == employee_id)
    if summary and summary.last_message_id:
        query = query.where(MessageHistory.id > summary.last_message_id)
    result = await db.execute(query.order_by(MessageHistory.id))
    return ChatContext(
        summary=summary.summary_text if summary else None,
        messages=list(result.scalars()),
    )


async def last_reply(db: AsyncSession, employee_id: int) -> str | None:
    """The assistant's latest reply, or None if there is none yet."""
    return await db.scalar(
        select(MessageHistory.content)
        .where(MessageHistory.employee_id == employee_id, MessageHistory.role == "assistant")
        .order_by(MessageHistory.id.desc())
        .limit(1)
    )


async def save_exchange(
    db: AsyncSession, employee_id: int, user_text: str, assistant_text: str, channel: str = "api"
) -> None:
    """Store the employee's message and the assistant's reply."""
    db.add_all(
        [
            MessageHistory(employee_id=employee_id, role="user", content=user_text, channel=channel),
            MessageHistory(
                employee_id=employee_id, role="assistant", content=assistant_text, channel=channel
            ),
        ]
    )
    await db.commit()

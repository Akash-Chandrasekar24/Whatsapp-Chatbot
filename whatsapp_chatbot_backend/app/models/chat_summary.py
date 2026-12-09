from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import EncryptedText


class ChatSummary(Base):
    """Rolling summary of an employee's older messages (one row per employee).

    The agent sends this summary + the latest few messages to the model,
    instead of the full history, to keep prompts short.
    """

    __tablename__ = "chat_summary"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.employee_id", ondelete="CASCADE"), unique=True
    )
    summary_text: Mapped[str] = mapped_column(EncryptedText)  # stored encrypted (Fernet)
    # The newest message already included in the summary.
    last_message_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("message_history.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

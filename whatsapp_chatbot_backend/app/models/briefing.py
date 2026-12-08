from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class BriefingState(Base):
    """Per employee: did they turn the daily briefing off, and when was the last one sent (so it goes out once a day)."""

    __tablename__ = "briefing_state"

    employee_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    opted_out: Mapped[bool] = mapped_column(Boolean, default=False)
    last_sent_on: Mapped[date | None] = mapped_column(Date)  # the day (local time) the briefing was last handled
    last_status: Mapped[str | None] = mapped_column(String(40))  # sent, skipped_not_connected, skipped_nothing, failed
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

import re
from datetime import datetime, timedelta
from typing import Self
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.config import settings
from app.core.pii import PLACEHOLDER_PATTERN

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_HOURS = 24
MAX_DAYS_AHEAD = 366
PAST_GRACE = timedelta(minutes=5)


def _clean_emails(value: list[str]) -> list[str]:
    cleaned = [a.strip().lower() for a in value if a and a.strip()]
    if not all(EMAIL.match(a) for a in cleaned):
        raise ValueError("every address must be a valid email address")
    return list(dict.fromkeys(cleaned))  # remove duplicates, keep order


def _no_placeholders(value: str) -> str:
    """A leftover <PERSON_9> means the model invented a placeholder: refuse, so it is never sent."""
    if PLACEHOLDER_PATTERN.search(value):
        raise ValueError("contains an unknown placeholder such as <PERSON_1>; write the real text")
    return value


class CalendarEventDraft(BaseModel):
    """A calendar event the model proposed. Times are local (India), without a time zone."""

    subject: str = Field(min_length=1, max_length=200)
    start: datetime
    end: datetime
    attendees: list[str] = Field(default_factory=list, max_length=20)
    location: str | None = Field(default=None, max_length=200)

    @field_validator("subject", "location")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        return value.strip() if value else value

    @field_validator("start", "end")
    @classmethod
    def to_local_naive(cls, value: datetime) -> datetime:
        if value.tzinfo:
            value = value.astimezone(ZoneInfo(settings.timezone)).replace(tzinfo=None)
        return value.replace(second=0, microsecond=0)

    @field_validator("attendees")
    @classmethod
    def check_attendees(cls, value: list[str]) -> list[str]:
        return _clean_emails(value)

    @model_validator(mode="after")
    def check_times(self) -> Self:
        now = datetime.now(ZoneInfo(settings.timezone)).replace(tzinfo=None)
        if self.end <= self.start:
            raise ValueError("end must be after start")
        if self.end - self.start > timedelta(hours=MAX_HOURS):
            raise ValueError(f"an event can be at most {MAX_HOURS} hours long")
        if self.start < now - PAST_GRACE:
            raise ValueError("start is in the past")
        if self.start > now + timedelta(days=MAX_DAYS_AHEAD):
            raise ValueError("start is more than a year away")
        return self


class EmailDraft(BaseModel):
    """An email the model proposed (plain text)."""

    to: list[str] = Field(min_length=1, max_length=20)
    cc: list[str] = Field(default_factory=list, max_length=20)
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=5000)

    @field_validator("to")
    @classmethod
    def check_to(cls, value: list[str]) -> list[str]:
        cleaned = _clean_emails(value)
        if not cleaned:
            raise ValueError("at least one recipient is needed")
        return cleaned

    @field_validator("cc")
    @classmethod
    def check_cc(cls, value: list[str]) -> list[str]:
        return _clean_emails(value)

    @field_validator("subject", "body")
    @classmethod
    def check_text(cls, value: str) -> str:
        value = _no_placeholders(value.strip())
        if not value:
            raise ValueError("must not be empty")
        return value


class TeamsMessageDraft(BaseModel):
    """A Teams chat message the model proposed (plain text)."""

    chat_id: str = Field(min_length=1, max_length=500)
    message: str = Field(min_length=1, max_length=4000)

    @field_validator("chat_id")
    @classmethod
    def strip_chat_id(cls, value: str) -> str:
        return value.strip()

    @field_validator("message")
    @classmethod
    def check_message(cls, value: str) -> str:
        value = _no_placeholders(value.strip())
        if not value:
            raise ValueError("must not be empty")
        return value

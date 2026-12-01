import re

from pydantic import BaseModel, Field, field_validator

MAX_MESSAGE_LENGTH = 2000


class ChatRequest(BaseModel):
    phone_number: str = Field(examples=["919042428639"])
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH, examples=["Hi"])

    @field_validator("phone_number")
    @classmethod
    def normalize_phone(cls, value: str) -> str:
        """Keep digits only, so '+91 90424 28639' and '919042428639' are the same."""
        digits = re.sub(r"\D", "", value)
        if not 10 <= len(digits) <= 15:
            raise ValueError("phone_number must have 10 to 15 digits, including country code")
        return digits

    @field_validator("message")
    @classmethod
    def strip_message(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("message must not be blank")
        return value


class ChatResponse(BaseModel):
    reply: str

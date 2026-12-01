from pydantic import BaseModel


class MicrosoftTokenResponse(BaseModel):
    """Response of Microsoft's token endpoint (code exchange and refresh)."""

    access_token: str
    refresh_token: str | None = None  # a refresh response may omit it; keep the old one then
    id_token: str | None = None
    expires_in: int
    scope: str | None = None

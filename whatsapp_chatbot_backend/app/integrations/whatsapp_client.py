import asyncio
import logging

import httpx

from app.core.config import settings
from app.core.exceptions import WhatsAppError

logger = logging.getLogger(__name__)

MAX_TEXT_LENGTH = 4000  # WhatsApp allows 4096 characters per message
MAX_ATTEMPTS = 3
RETRY_DELAYS_SECONDS = (1, 3)


class WhatsAppClient:
    """Sends text messages through the WhatsApp Cloud API."""

    def __init__(self) -> None:
        self._http = httpx.AsyncClient(
            base_url=f"{settings.whatsapp_base_url}/{settings.whatsapp_api_version}",
            headers={"Authorization": f"Bearer {settings.whatsapp_access_token.get_secret_value()}"},
            timeout=30,
        )
        self._messages_path = f"/{settings.whatsapp_phone_number_id}/messages"

    async def close(self) -> None:
        await self._http.aclose()

    async def send_text(self, to: str, text: str) -> None:
        """Send a reply. Long text is split into several messages."""
        for start in range(0, max(len(text), 1), MAX_TEXT_LENGTH):
            payload = {"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text[start : start + MAX_TEXT_LENGTH]}}
            await self._post(payload)

    async def send_template(self, to: str, name: str, language: str, params: list[str]) -> None:
        """Send an approved message template (the only kind of message WhatsApp allows outside the 24-hour window)."""
        body = [{"type": "text", "text": p} for p in params]
        payload = {
            "messaging_product": "whatsapp", "to": to, "type": "template",
            "template": {"name": name, "language": {"code": language}, "components": [{"type": "body", "parameters": body}]},
        }
        await self._post(payload)

    async def send_buttons(self, to: str, body: str, buttons: list[tuple[str, str]]) -> None:
        """A message with tap buttons, each (id, title). WhatsApp: at most 3 buttons, title up to 20
        characters, body up to 1024 characters. The id comes back when the employee taps the button."""
        await self._post(
            {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": to,
                "type": "interactive",
                "interactive": {
                    "type": "button",
                    "body": {"text": body},
                    "action": {"buttons": [{"type": "reply", "reply": {"id": i, "title": t}} for i, t in buttons]},
                },
            }
        )

    async def send_link_button(self, to: str, body: str, label: str, url: str) -> None:
        """A message with one button that opens a link. WhatsApp: label up to 20 characters, body up to 1024."""
        await self._post(
            {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": to,
                "type": "interactive",
                "interactive": {
                    "type": "cta_url",
                    "body": {"text": body},
                    "action": {"name": "cta_url", "parameters": {"display_text": label, "url": url}},
                },
            }
        )

    async def mark_read_typing(self, message_id: str) -> None:
        """Blue ticks on the employee's message plus the "typing…" indicator (WhatsApp clears it after ~25 s
        or when we send a message). Cosmetic, so one attempt only."""
        await self._post(
            {"messaging_product": "whatsapp", "status": "read", "message_id": message_id, "typing_indicator": {"type": "text"}},
            attempts=1,
        )

    async def react(self, to: str, message_id: str, emoji: str) -> None:
        """Put an emoji reaction on the employee's message (a new one replaces the old). One attempt only."""
        await self._post(
            {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": to,
                "type": "reaction",
                "reaction": {"message_id": message_id, "emoji": emoji},
            },
            attempts=1,
        )

    async def _post(self, payload: dict, attempts: int = MAX_ATTEMPTS) -> None:
        for attempt in range(1, attempts + 1):
            try:
                response = await self._http.post(self._messages_path, json=payload)
            except httpx.TransportError as exc:
                error = f"connection error ({type(exc).__name__})"
            else:
                if response.status_code == 200:
                    return
                error = f"HTTP {response.status_code}: {self._error_message(response)}"
                if response.status_code != 429 and response.status_code < 500:
                    raise WhatsAppError(f"WhatsApp rejected the message: {error}")

            logger.warning("WhatsApp send failed (attempt %d/%d): %s", attempt, attempts, error)
            if attempt < attempts:
                await asyncio.sleep(RETRY_DELAYS_SECONDS[attempt - 1])
        raise WhatsAppError(f"WhatsApp send failed after {attempts} attempts: {error}")

    @staticmethod
    def _error_message(response: httpx.Response) -> str:
        try:
            return str(response.json()["error"]["message"])[:300]
        except (ValueError, KeyError, TypeError):
            return "no error details"

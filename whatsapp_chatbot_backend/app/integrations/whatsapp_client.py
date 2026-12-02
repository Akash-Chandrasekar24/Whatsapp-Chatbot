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
            await self._post(to, text[start : start + MAX_TEXT_LENGTH])

    async def _post(self, to: str, body: str) -> None:
        payload = {"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": body}}
        for attempt in range(1, MAX_ATTEMPTS + 1):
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

            logger.warning("WhatsApp send failed (attempt %d/%d): %s", attempt, MAX_ATTEMPTS, error)
            if attempt < MAX_ATTEMPTS:
                await asyncio.sleep(RETRY_DELAYS_SECONDS[attempt - 1])
        raise WhatsAppError(f"WhatsApp send failed after {MAX_ATTEMPTS} attempts: {error}")

    @staticmethod
    def _error_message(response: httpx.Response) -> str:
        try:
            return str(response.json()["error"]["message"])[:300]
        except (ValueError, KeyError, TypeError):
            return "no error details"

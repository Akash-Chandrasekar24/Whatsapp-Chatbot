import asyncio
import logging
import time
from dataclasses import dataclass

import httpx

from app.core import egress
from app.core.config import settings
from app.core.exceptions import DomoError

logger = logging.getLogger(__name__)

TEXT_GENERATION_PATH = "/api/ai/v1/text/generation"
MAX_ATTEMPTS = 3
RETRY_DELAYS_SECONDS = (1, 3)


@dataclass
class DomoResult:
    text: str
    input_tokens: int
    output_tokens: int
    latency_ms: int


class DomoClient:
    """Calls the Domo text-generation API (one prompt in, one text out)."""

    def __init__(self) -> None:
        self._http = httpx.AsyncClient(
            base_url=settings.domo_base_url,
            headers={"X-DOMO-Developer-Token": settings.domo_api_key.get_secret_value()},
            timeout=settings.domo_timeout_seconds,
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def generate(self, prompt: str) -> DomoResult:
        """Send a prompt to the model. Retries connection errors, 429 and 5xx."""
        body = {"input": egress.enforce(prompt), "model": settings.domo_model}  # every prompt passes the egress check
        for attempt in range(1, MAX_ATTEMPTS + 1):
            started = time.perf_counter()
            try:
                response = await self._http.post(TEXT_GENERATION_PATH, json=body)
            except httpx.TimeoutException as exc:
                # A timeout already waited the full limit; do not wait again.
                raise DomoError("Domo request timed out") from exc
            except httpx.TransportError as exc:
                error = f"connection error ({type(exc).__name__})"
            else:
                if response.status_code == 200:
                    return self._parse(response, started)
                error = f"HTTP {response.status_code}"
                if response.status_code != 429 and response.status_code < 500:
                    raise DomoError(f"Domo rejected the request: {error}")

            logger.warning("Domo call failed (attempt %d/%d): %s", attempt, MAX_ATTEMPTS, error)
            if attempt < MAX_ATTEMPTS:
                await asyncio.sleep(RETRY_DELAYS_SECONDS[attempt - 1])
        raise DomoError(f"Domo call failed after {MAX_ATTEMPTS} attempts: {error}")

    @staticmethod
    def _parse(response: httpx.Response, started: float) -> DomoResult:
        data = response.json()
        text = data.get("output")
        if text is None and data.get("choices"):
            text = data["choices"][0].get("output")
        if not isinstance(text, str):
            raise DomoError("Domo response has no text output")

        usage = data.get("modelProviderUsage") or {}
        result = DomoResult(
            text=text,
            input_tokens=usage.get("inputTokens") or 0,
            output_tokens=usage.get("outputTokens") or 0,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
        logger.info(
            "Domo call ok: %d ms, %d input tokens, %d output tokens",
            result.latency_ms,
            result.input_tokens,
            result.output_tokens,
        )
        return result

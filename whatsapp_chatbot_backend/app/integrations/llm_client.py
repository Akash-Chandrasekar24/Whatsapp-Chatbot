import logging
import time

import httpx

from app.core import egress
from app.core.config import settings
from app.core.exceptions import DomoError
from app.integrations.domo_client import DomoClient, DomoResult

logger = logging.getLogger(__name__)


class _LiteLLMUnavailable(Exception):
    """The LiteLLM proxy did not give a usable answer. `proxy_broken` = the proxy itself is down or misconfigured (so
    it could not try its own Domo fallback); otherwise it already tried Domo and failed."""

    def __init__(self, why: str, proxy_broken: bool) -> None:
        super().__init__(why)
        self.proxy_broken = proxy_broken


class LlmClient:
    """The one place the agent calls a model.

    Every model goes through the LiteLLM proxy: Sonnet, Haiku and Domo (routing, retries, rate limits, fallback to Domo,
    metrics). Only if the proxy is not set up, or is down or misconfigured, does the backend call Domo directly.
    Every prompt passes the egress check first.
    `tier` is "agent" (Sonnet: the agent loop) or "light" (Haiku: summaries and simple messages).
    """

    def __init__(self, domo: DomoClient) -> None:
        self._domo = domo
        self._http: httpx.AsyncClient | None = None
        if settings.litellm_base_url:
            headers = {}
            if settings.litellm_api_key:
                headers["Authorization"] = f"Bearer {settings.litellm_api_key.get_secret_value()}"
            self._http = httpx.AsyncClient(
                base_url=settings.litellm_base_url.rstrip("/"), headers=headers, timeout=settings.litellm_timeout_seconds
            )

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()

    async def generate(self, prompt: str, tier: str = "agent") -> DomoResult:
        if self._http is None:
            return await self._domo.generate(prompt)  # Domo checks the prompt itself
        prompt = egress.enforce(prompt)  # a blocked prompt is not retried with Domo: the prompt is the problem
        try:
            return await self._litellm(prompt, tier)
        except _LiteLLMUnavailable as exc:
            if not exc.proxy_broken:  # the proxy already tried Domo after Claude; asking Domo again only doubles the wait
                raise DomoError(f"The model call failed through LiteLLM ({exc})") from exc
            logger.warning("LiteLLM proxy unusable (%s); calling Domo directly", exc)
            return await self._domo.generate(prompt)

    async def _litellm(self, prompt: str, tier: str) -> DomoResult:
        model = settings.litellm_light_model if tier == "light" else settings.litellm_agent_model
        body = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": settings.llm_max_output_tokens,
        }
        started = time.perf_counter()
        try:
            response = await self._http.post("/chat/completions", json=body)
        except httpx.TimeoutException as exc:
            raise _LiteLLMUnavailable("timeout", proxy_broken=False) from exc
        except httpx.HTTPError as exc:  # cannot connect: the proxy is down
            raise _LiteLLMUnavailable(type(exc).__name__, proxy_broken=True) from exc
        if response.status_code != 200:
            # 401/403/404 = wrong master key or model name: a setup problem. Other errors are after the proxy's own fallback.
            raise _LiteLLMUnavailable(f"HTTP {response.status_code}", proxy_broken=response.status_code in (401, 403, 404))
        try:
            data = response.json()
            text = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise _LiteLLMUnavailable("unexpected response shape", proxy_broken=True) from exc
        if not isinstance(text, str) or not text:
            raise _LiteLLMUnavailable("empty answer", proxy_broken=False)

        usage = data.get("usage") or {}
        result = DomoResult(
            text=text,
            input_tokens=usage.get("prompt_tokens") or 0,
            output_tokens=usage.get("completion_tokens") or 0,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
        logger.info(
            "LiteLLM call ok (%s): %d ms, %d input tokens, %d output tokens",
            model, result.latency_ms, result.input_tokens, result.output_tokens,
        )
        return result

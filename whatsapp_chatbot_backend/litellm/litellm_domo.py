"""Domo as a LiteLLM model, so Domo calls go through the proxy like Sonnet and Haiku (metrics, retries, fallback).

Domo's API is not OpenAI-style: POST /api/ai/v1/text/generation with {"input", "model"} and a developer token header,
answer in {"output"}. LiteLLM loads this file from next to litellm_config.yaml (litellm_settings.custom_provider_map).
Settings come from the proxy's environment: DOMO_BASE_URL, DOMO_API_KEY, DOMO_MODEL.

The egress check (secrets, cards) is NOT done here: the backend runs it before any prompt reaches the proxy.
"""

import os
import time

import httpx
import litellm
from litellm import CustomLLM, ModelResponse, Usage

PATH = "/api/ai/v1/text/generation"
PROVIDER = "domo"


def _flatten(messages: list[dict]) -> str:
    """Domo takes one text. The backend sends a single user message; if there are several, join them."""
    parts = [m["content"] if isinstance(m["content"], str) else str(m["content"]) for m in messages]
    return "\n\n".join(parts)


class DomoLLM(CustomLLM):
    async def acompletion(self, model, messages, model_response: ModelResponse, timeout=None, **kwargs) -> ModelResponse:
        base_url, token = os.environ.get("DOMO_BASE_URL", ""), os.environ.get("DOMO_API_KEY", "")
        if not base_url or not token:
            raise litellm.AuthenticationError("DOMO_BASE_URL / DOMO_API_KEY not set on the proxy", PROVIDER, model)
        seconds = float(timeout) if isinstance(timeout, (int, float)) else float(os.environ.get("DOMO_TIMEOUT_SECONDS", 60))
        body = {"input": _flatten(messages), "model": os.environ.get("DOMO_MODEL", model)}
        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=seconds) as http:
                response = await http.post(PATH, json=body, headers={"X-DOMO-Developer-Token": token})
        except httpx.TimeoutException as exc:
            raise litellm.Timeout(f"Domo timed out after {seconds:g}s", model, PROVIDER) from exc
        except httpx.TransportError as exc:
            raise litellm.APIConnectionError(f"Domo connection error ({type(exc).__name__})", PROVIDER, model) from exc

        status = response.status_code
        if status in (401, 403):
            raise litellm.AuthenticationError(f"Domo rejected the token (HTTP {status})", PROVIDER, model)
        if status == 429:
            raise litellm.RateLimitError("Domo rate limit (HTTP 429)", PROVIDER, model)
        if status >= 500:
            raise litellm.InternalServerError(f"Domo error (HTTP {status})", PROVIDER, model)
        if status != 200:
            raise litellm.BadRequestError(f"Domo rejected the request (HTTP {status})", model, PROVIDER)

        data = response.json()
        text = data.get("output")
        if text is None and data.get("choices"):
            text = data["choices"][0].get("output")
        if not isinstance(text, str):
            raise litellm.InternalServerError("Domo answer has no text output", PROVIDER, model)

        usage = data.get("modelProviderUsage") or {}
        used_in, used_out = usage.get("inputTokens") or 0, usage.get("outputTokens") or 0
        model_response.choices[0].message.content = text  # type: ignore[union-attr]
        model_response.choices[0].finish_reason = "stop"  # type: ignore[union-attr]
        model_response.model = model
        setattr(model_response, "usage", Usage(prompt_tokens=used_in, completion_tokens=used_out, total_tokens=used_in + used_out))
        model_response._hidden_params["domo_ms"] = int((time.perf_counter() - started) * 1000)
        return model_response


domo_llm = DomoLLM()

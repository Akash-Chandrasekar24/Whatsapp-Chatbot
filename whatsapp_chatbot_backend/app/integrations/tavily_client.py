import logging
import time
from typing import Any

import httpx

from app.core import egress
from app.core.config import settings
from app.core.egress import EgressBlocked
from app.core.exceptions import TavilyError

logger = logging.getLogger(__name__)

SEARCH_PATH = "/search"
MAX_QUERY_CHARS = 400
MAX_SNIPPET_CHARS = 1500


class TavilyClient:
    """Async client for the Tavily web search REST API."""

    def __init__(self, api_key: str | None = None, base_url: str | None = None) -> None:
        token = api_key or (settings.tavily_api_key.get_secret_value() if settings.tavily_api_key else "")
        if not token:
            raise ValueError("TAVILY_API_KEY is not configured")
        self._http = httpx.AsyncClient(
            base_url=(base_url or settings.tavily_base_url).rstrip("/"),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            timeout=settings.tavily_timeout_seconds,
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def search(
        self,
        query: str,
        *,
        max_results: int | None = None,
        topic: str = "general",
        include_domains: list[str] | None = None,
    ) -> list[dict[str, str]]:
        """Run a web search after checking the query for unmasked secrets or PII."""
        cleaned = query.strip()[:MAX_QUERY_CHARS]
        if not cleaned:
            raise TavilyError("Search query cannot be empty.")
        try:
            safe_query = egress.enforce(cleaned)
        except EgressBlocked as exc:
            raise TavilyError("Search query contains sensitive data and was blocked.") from exc

        limit = max(1, min(max_results or settings.tavily_max_results, 10))
        body: dict[str, Any] = {
            "query": safe_query,
            "search_depth": settings.tavily_search_depth,
            "topic": topic if topic in {"general", "news"} else "general",
            "max_results": limit,
            "include_answer": False,
            "include_raw_content": False,
        }
        if include_domains:
            domains = [d.strip() for d in include_domains if isinstance(d, str) and d.strip()][:10]
            if domains:
                body["include_domains"] = domains

        started = time.perf_counter()
        try:
            response = await self._http.post(SEARCH_PATH, json=body)
        except httpx.TimeoutException as exc:
            raise TavilyError("Web search timed out.") from exc
        except httpx.HTTPError as exc:
            raise TavilyError(f"Web search connection error ({type(exc).__name__}).") from exc

        if response.status_code != 200:
            logger.warning("Tavily search failed with HTTP %d", response.status_code)
            raise TavilyError(f"Web search failed (HTTP {response.status_code}).")

        try:
            payload = response.json()
            raw_results = payload.get("results") or []
        except (ValueError, AttributeError) as exc:
            raise TavilyError("Web search returned an unexpected response.") from exc

        results: list[dict[str, str]] = []
        for item in raw_results[:limit]:
            if not isinstance(item, dict):
                continue
            results.append(
                {
                    "title": str(item.get("title") or "")[:300],
                    "url": str(item.get("url") or "")[:500],
                    "content": str(item.get("content") or "")[:MAX_SNIPPET_CHARS],
                }
            )
        logger.info("Tavily search ok: %d ms, %d result(s)", int((time.perf_counter() - started) * 1000), len(results))
        return results

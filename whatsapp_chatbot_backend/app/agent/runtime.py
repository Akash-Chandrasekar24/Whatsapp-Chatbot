import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from app.agent.graph import build_graph
from app.agent.guardrails.rails import Rails
from app.core.config import settings
from app.core.pii import PiiDetector
from app.integrations.decision_router import DecisionRouter
from app.integrations.domo_client import DomoClient
from app.integrations.llm_client import LlmClient
from app.integrations.tavily_client import TavilyClient
from app.integrations.whatsapp_client import WhatsAppClient

logger = logging.getLogger(__name__)


@dataclass
class AgentRuntime:
    """Heavy objects created once at startup and shared by every request."""

    domo: DomoClient
    llm: LlmClient  # Claude through LiteLLM, Domo as the fallback
    router: DecisionRouter  # decision model: classifies each message before the agent runs
    detector: PiiDetector
    rails: Rails
    graph: Any  # the compiled LangGraph
    whatsapp: WhatsAppClient | None = None  # None until the WhatsApp settings are filled in
    tavily: TavilyClient | None = None  # None until TAVILY_API_KEY is filled in

    @classmethod
    async def create(cls) -> "AgentRuntime":
        detector = await asyncio.to_thread(PiiDetector)  # loads the spaCy model, a few seconds
        rails = Rails()
        await rails.check_input("warm up")  # NeMo starts lazily; do it now, not on the first message
        whatsapp = None
        if settings.whatsapp_access_token and settings.whatsapp_phone_number_id:
            whatsapp = WhatsAppClient()
        else:
            logger.warning("WhatsApp is not configured (token or phone number id missing): replies are disabled")
        tavily = TavilyClient() if settings.tavily_api_key else None
        if tavily is None:
            logger.info("Tavily web search is off (set TAVILY_API_KEY to enable web_search)")
        logger.info("Agent runtime ready")
        domo = DomoClient()
        return cls(
            domo=domo, llm=LlmClient(domo), router=DecisionRouter(), detector=detector, rails=rails,
            graph=build_graph(), whatsapp=whatsapp, tavily=tavily,
        )

    async def close(self) -> None:
        await self.llm.close()
        await self.router.close()
        await self.domo.close()
        if self.whatsapp is not None:
            await self.whatsapp.close()
        if self.tavily is not None:
            await self.tavily.close()

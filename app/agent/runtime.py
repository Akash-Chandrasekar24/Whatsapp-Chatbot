import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from app.agent.graph import build_graph
from app.agent.guardrails.rails import Rails
from app.core.pii import PiiDetector
from app.integrations.domo_client import DomoClient

logger = logging.getLogger(__name__)


@dataclass
class AgentRuntime:
    """Heavy objects created once at startup and shared by every request."""

    domo: DomoClient
    detector: PiiDetector
    rails: Rails
    graph: Any  # the compiled LangGraph

    @classmethod
    async def create(cls) -> "AgentRuntime":
        detector = await asyncio.to_thread(PiiDetector)  # loads the spaCy model, a few seconds
        rails = Rails()
        await rails.check_input("warm up")  # NeMo starts lazily; do it now, not on the first message
        logger.info("Agent runtime ready")
        return cls(domo=DomoClient(), detector=detector, rails=rails, graph=build_graph())

    async def close(self) -> None:
        await self.domo.close()

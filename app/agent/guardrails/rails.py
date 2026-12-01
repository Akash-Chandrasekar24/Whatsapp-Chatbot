from pathlib import Path

from nemoguardrails import RailsConfig
from nemoguardrails.guardrails.guardrails import Guardrails
from nemoguardrails.rails.llm.options import RailType

CONFIG_DIR = Path(__file__).parent  # holds config.yml with the patterns


class Rails:
    """NeMo Guardrails with regex rails only (no LLM call). Returns the name of the rail that blocked."""

    def __init__(self) -> None:
        self._rails = Guardrails(RailsConfig.from_path(str(CONFIG_DIR)))

    async def check_input(self, user_text: str) -> str | None:
        """Prompt-injection / jailbreak check on the employee's message."""
        result = await self._rails.check_async(
            [{"role": "user", "content": user_text}], rail_types=[RailType.INPUT]
        )
        return result.rail if result.status.value == "blocked" else None

    async def check_output(self, reply: str) -> str | None:
        """Leak check on the final reply (access tokens, system-prompt canary)."""
        result = await self._rails.check_async(
            [{"role": "user", "content": "."}, {"role": "assistant", "content": reply}],
            rail_types=[RailType.OUTPUT],
        )
        return result.rail if result.status.value == "blocked" else None

import asyncio
import logging
import re
import time
from pathlib import Path

import yaml
from nemoguardrails import RailsConfig
from nemoguardrails.guardrails.guardrails import Guardrails
from nemoguardrails.rails.llm.options import RailType

from app.core import egress
from app.core.config import settings
from app.core.egress import EgressBlocked

logger = logging.getLogger(__name__)

CONFIG_DIR = Path(__file__).parent  # holds config.yml with the regex patterns
NEMOGUARD_PROMPTS = Path(__file__).parents[1] / "nemoguard_prompts.yaml"  # kept outside CONFIG_DIR: NeMo reads that whole folder

# NVIDIA's model names for the NIMs (each runs as its own service; the URLs come from settings).
MODEL_RAIL_PAUSE_SECONDS = 60  # after a model rail fails, skip the model rails this long (each failed try takes seconds)
TOPIC_CONTROL_MODEL = "nvidia/llama-3.1-nemoguard-8b-topic-control"


# Content-safety models that take the plain message (no taxonomy prompt). They differ in how they answer, so each
# kind of model gets its own NeMo output parsers (matched on part of the model name):
#   nemotron-3.5-content-safety          answers in plain lines ("User Safety: unsafe")
#   llama-3.1-nemotron-safety-guard-*    answers in JSON ({"User Safety": "unsafe", ...})
# Any other name (the older Llama NemoGuard model) keeps the taxonomy prompts from nemoguard_prompts.yaml.
PLAIN_MESSAGE_PARSERS = {
    "nemotron-3.5-content-safety": ("nemotron_content_safety_parse_prompt_safety", "nemotron_content_safety_parse_response_safety"),
    "nemotron-safety-guard": ("nemoguard_parse_prompt_safety", "nemoguard_parse_response_safety"),
}


def _plain_message_parsers(model: str) -> tuple[str, str] | None:
    return next((p for name, p in PLAIN_MESSAGE_PARSERS.items() if name in model.lower()), None)


def _plain_message_prompts(parsers: tuple[str, str]) -> list[dict]:
    return [
        {
            "task": "content_safety_check_input $model=content_safety",
            "messages": [{"type": "user", "content": "{{ user_input }}"}],
            "output_parser": parsers[0],
            "max_tokens": 100,
        },
        {
            "task": "content_safety_check_output $model=content_safety",
            "messages": [
                {"type": "user", "content": "{{ user_input }}"},
                {"type": "assistant", "content": "{{ bot_response }}"},
            ],
            "output_parser": parsers[1],
            "max_tokens": 100,
        },
    ]


def _model_rails_config() -> RailsConfig | None:
    """Rails backed by NemoGuard models, for the models that have a URL in settings. None = no model rails."""
    key = settings.nemoguard_api_key.get_secret_value() if settings.nemoguard_api_key else "not-needed"
    models: list[dict] = []
    input_flows: list[str] = []
    output_flows: list[str] = []
    rail_config: dict = {}

    def add(kind: str, model: str, url: str, **extra) -> None:
        parameters = {"base_url": url, "api_key": key, **extra}
        models.append({"type": kind, "engine": "nim", "model": model, "parameters": parameters})

    safety_model = settings.nemoguard_content_safety_model
    plain = _plain_message_parsers(safety_model)
    if settings.nemoguard_content_safety_url:
        add("content_safety", safety_model, settings.nemoguard_content_safety_url, **({"temperature": 0.01} if plain else {}))
        input_flows.append("content safety check input $model=content_safety")
        output_flows.append("content safety check output $model=content_safety")
    if settings.nemoguard_topic_control_url:
        add("topic_control", TOPIC_CONTROL_MODEL, settings.nemoguard_topic_control_url)
        input_flows.append("topic safety check input $model=topic_control")
    if settings.nemoguard_jailbreak_url:
        rail_config["jailbreak_detection"] = {
            "nim_base_url": settings.nemoguard_jailbreak_url,
            "nim_server_endpoint": settings.nemoguard_jailbreak_endpoint,
        }
        input_flows.append("jailbreak detection model")
    if not input_flows:
        return None

    prompts = yaml.safe_load(NEMOGUARD_PROMPTS.read_text(encoding="utf-8"))["prompts"]
    if plain:
        prompts = [p for p in prompts if not p["task"].startswith("content_safety_check")] + _plain_message_prompts(plain)
    config = {
        "models": models,
        "prompts": prompts,
        "rails": {"input": {"flows": input_flows}, "output": {"flows": output_flows}, "config": rail_config},
    }
    return RailsConfig.from_content(config=config)


class Rails:
    """NeMo Guardrails: regex rails (always on, no model call) plus NemoGuard model rails (when their URLs are set).
    Each check returns the name of the rail that blocked, or None."""

    def __init__(self) -> None:
        self._regex = Guardrails(RailsConfig.from_path(str(CONFIG_DIR)))
        models = _model_rails_config()
        self._models = Guardrails(models) if models else None
        self._models_paused_until = 0.0
        self._background: set[asyncio.Task] = set()  # log-mode checks still running (a task must be referenced)

    async def check_input(self, user_text: str, masked_text: str | None = None, models: bool = True) -> str | None:
        """Prompt-injection / jailbreak check on the employee's message. The model rails see the masked text only.
        models=False runs the regex rails only (used for tool results: many small checks, and not worth a model call)."""
        rail = await self._blocked(self._regex, [{"role": "user", "content": user_text}], RailType.INPUT)
        if rail or self._models is None or not models:
            return rail
        return await self._model_blocked([{"role": "user", "content": masked_text or user_text}], RailType.INPUT)

    async def check_output(self, reply: str, masked_reply: str | None = None, masked_user: str = ".") -> str | None:
        """Leak check on the final reply (access tokens, system-prompt canary). The model rails see the masked reply."""
        rail = await self._blocked(
            self._regex, [{"role": "user", "content": "."}, {"role": "assistant", "content": reply}], RailType.OUTPUT
        )
        if rail or self._models is None:
            return rail
        messages = [{"role": "user", "content": masked_user}, {"role": "assistant", "content": masked_reply or reply}]
        return await self._model_blocked(messages, RailType.OUTPUT)

    @staticmethod
    async def _blocked(rails: Guardrails, messages: list[dict], rail_type: RailType) -> str | None:
        result = await rails.check_async(messages, rail_types=[rail_type])
        return result.rail if result.status.value == "blocked" else None

    async def _model_blocked(self, messages: list[dict], rail_type: RailType) -> str | None:
        mode = settings.nemoguard_mode if rail_type == RailType.INPUT else settings.nemoguard_output_mode
        if mode == "log":
            # Log mode never changes the outcome, so the employee must not wait for it: check in the background.
            task = asyncio.create_task(self._model_check(messages, rail_type, mode))
            self._background.add(task)
            task.add_done_callback(self._background.discard)
            return None
        return await self._model_check(messages, rail_type, mode)

    async def _model_check(self, messages: list[dict], rail_type: RailType, mode: str) -> str | None:
        if time.monotonic() < self._models_paused_until:
            return self._unavailable(rail_type, mode)
        try:
            # These models may be hosted by a vendor: send only text that passed the egress check as well.
            messages = [{**m, "content": egress.enforce(m["content"])} for m in messages]
        except EgressBlocked as exc:
            logger.warning("Message not sent to the NemoGuard models (%s)", exc)
            return None
        try:
            result = await asyncio.wait_for(
                self._models.check_async(messages, rail_types=[rail_type]), settings.nemoguard_timeout_seconds
            )
        except asyncio.TimeoutError:
            return self._model_rail_failed(f"no answer within {settings.nemoguard_timeout_seconds:g}s", rail_type, mode)
        except Exception as exc:
            return self._model_rail_failed(type(exc).__name__, rail_type, mode)
        if result.status.value != "blocked":
            return None
        # NeMo reports a rail that could not run (its NIM is down, slow or answered garbage) as a block whose
        # reason ends in "error". That is not a verdict on the message, so it must not stop the message.
        if re.search(r"\berror\b", result.reason or "", re.IGNORECASE):
            return self._model_rail_failed(result.reason, rail_type, mode)
        if mode == "log":
            logger.warning("NemoGuard rail '%s' would block this message (log mode, letting it through)", result.rail)
            return None
        return result.rail

    @staticmethod
    def _unavailable(rail_type: RailType, mode: str) -> str | None:
        """Fail closed: an enforcing input rail that cannot answer stops the message."""
        closed = settings.guardrail_fail_mode == "closed" and mode == "enforce" and rail_type == RailType.INPUT
        return "nemoguard:unavailable" if closed else None

    def _model_rail_failed(self, why: str, rail_type: RailType, mode: str) -> str | None:
        logger.warning("NemoGuard model rail did not work (%s); continuing without it for %ds", why, MODEL_RAIL_PAUSE_SECONDS)
        self._models_paused_until = time.monotonic() + MODEL_RAIL_PAUSE_SECONDS
        return self._unavailable(rail_type, mode)

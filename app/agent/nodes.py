import json
import logging
import time
from typing import TYPE_CHECKING, Any

from jsonschema import ValidationError as ArgumentsInvalid
from jsonschema import validate
from langchain_core.runnables import RunnableConfig
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.prompts import (
    BLOCKED_INPUT_REPLY,
    BLOCKED_OUTPUT_REPLY,
    CONNECT_TOOL,
    FALLBACK_REPLY,
    RETRY_NOTICE,
    TOOL_LIMIT_REPLY,
    build_prompt,
)
from app.agent.skills import active_instructions
from app.agent.state import AgentState
from app.agent.tools import get_allowed_mcp_tools
from app.core.config import settings
from app.core.exceptions import McpError, MicrosoftAuthError
from app.core.tokens import estimate_tokens, truncate_to_tokens
from app.integrations import mcp_client
from app.schemas.agent import ModelDecision
from app.services import event_service, message_service, oauth_service

if TYPE_CHECKING:
    from app.agent.runtime import AgentRuntime

logger = logging.getLogger(__name__)

MODEL_ATTEMPTS = 2  # one retry if the model does not return valid JSON


def _deps(config: RunnableConfig) -> tuple[AsyncSession, "AgentRuntime"]:
    configurable = config["configurable"]
    return configurable["db"], configurable["runtime"]


# ---------- Node 1: input guardrails ----------
async def input_guardrails(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """NeMo check for prompt injection. A blocked message never reaches the model."""
    db, runtime = _deps(config)
    rail = await runtime.rails.check_input(state["user_message"])
    if rail is None:
        return {"blocked": False}
    logger.warning("Input blocked by '%s' (employee %s)", rail, state["employee_id"])
    await event_service.log_event(db, "chat_blocked_input", "failure", state["employee_id"], {"rail": rail})
    return {"blocked": True, "answer": BLOCKED_INPUT_REPLY}


# ---------- Node 2: load context ----------
async def load_context(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Load summary + history, check the Microsoft connection, list allowed tools. All text is masked."""
    db, _ = _deps(config)
    employee_id = state["employee_id"]
    vault = state["vault"]

    tools = [CONNECT_TOOL]
    token = None
    try:
        token = await oauth_service.get_valid_access_token(db, employee_id)  # None = not connected
    except MicrosoftAuthError:
        logger.warning("Could not refresh Microsoft token for employee %s", employee_id)
    if token:
        try:
            tools += await get_allowed_mcp_tools(employee_id, token)
        except McpError:
            await event_service.log_event(db, "mcp_list_tools_failed", "failure", employee_id)

    context = await message_service.get_context(db, employee_id)
    recent, tokens_used = [], 0
    for message in reversed(context.messages):  # newest first, stop at the context budget
        tokens_used += estimate_tokens(message.content)
        if tokens_used > settings.agent_max_context_tokens:
            break
        recent.append(message)
    history = [
        f"{'Employee' if m.role == 'user' else 'Assistant'}: {await vault.mask(m.content)}"
        for m in reversed(recent)
    ]

    return {
        "masked_message": await vault.mask(state["user_message"]),
        "summary": await vault.mask(context.summary) if context.summary else None,
        "history": history,
        "microsoft_connected": token is not None,
        "skills": active_instructions({t.name for t in tools}),
        "tools": tools,
    }


# ---------- Node 3: call the model ----------
async def call_model(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Ask Domo what to do next: call a tool, or give the final answer."""
    _, runtime = _deps(config)
    prompt = build_prompt(
        skills=state["skills"],
        microsoft_connected=state["microsoft_connected"],
        summary=state["summary"],
        history=state["history"],
        user_message=state["masked_message"],
        scratchpad=state["scratchpad"],
    )

    usage = {
        "model_calls": state["model_calls"],
        "input_tokens": state["input_tokens"],
        "output_tokens": state["output_tokens"],
    }
    decision = None
    for _ in range(MODEL_ATTEMPTS):
        result = await runtime.domo.generate(prompt)
        usage["model_calls"] += 1
        usage["input_tokens"] += result.input_tokens
        usage["output_tokens"] += result.output_tokens
        decision = parse_decision(result.text)
        if decision:
            break
        prompt += RETRY_NOTICE

    if decision is None:
        return {**usage, "decision": None, "answer": FALLBACK_REPLY}
    if decision.action == "answer":
        return {**usage, "decision": None, "answer": decision.answer}
    if state["tool_calls"] >= settings.agent_max_tool_calls:
        return {**usage, "decision": None, "answer": TOOL_LIMIT_REPLY}
    return {**usage, "decision": decision}


def parse_decision(text: str) -> ModelDecision | None:
    """Read the model's JSON reply. Returns None if it is missing or does not match the format."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        return ModelDecision.model_validate_json(text[start : end + 1])
    except ValidationError:
        return None


# ---------- Node 4: run a tool ----------
async def run_tool(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Run the tool the model chose, after our own checks. The model never sees tokens or employee ids."""
    db, _ = _deps(config)
    employee_id = state["employee_id"]
    vault = state["vault"]
    decision = state["decision"]
    name = decision.tool
    connect_url = state.get("connect_url")

    tool = next((t for t in state["tools"] if t.name == name), None)
    if tool is None:  # not on the allowlist, or does not exist
        await event_service.log_event(db, "tool_rejected", "failure", employee_id, {"tool": name})
        observation = f"Tool '{name}' is not available. Use only the listed tools."
    else:
        arguments = vault.restore_value(decision.arguments)  # placeholders back to real values
        if tool.source == "local":
            connect_url = await oauth_service.create_connect_url(db, employee_id, state["employee_email"])
            observation = (
                "A Microsoft sign-in link was created. It is added to your reply automatically; "
                "do not write it yourself. Tell the employee to open it within "
                f"{settings.oauth_state_ttl_minutes} minutes."
            )
        else:
            observation, connect_url = await _run_mcp_tool(db, state, name, arguments, connect_url)

    observation = await vault.mask(truncate_to_tokens(observation, settings.agent_tool_result_max_tokens))
    arguments_shown = json.dumps(decision.arguments, ensure_ascii=False)
    return {
        "scratchpad": [*state["scratchpad"], f"[{state['tool_calls'] + 1}] {name}({arguments_shown}) ->\n{observation}"],
        "tool_calls": state["tool_calls"] + 1,
        "connect_url": connect_url,
        "decision": None,
    }


async def _run_mcp_tool(
    db: AsyncSession, state: AgentState, name: str, arguments: dict[str, Any], connect_url: str | None
) -> tuple[str, str | None]:
    """Call one MCP tool as this employee. Returns (text for the model, sign-in link if one was made)."""
    employee_id = state["employee_id"]
    tool = next(t for t in state["tools"] if t.name == name)

    if tool.input_schema:
        try:
            validate(arguments, tool.input_schema)
        except ArgumentsInvalid as exc:
            # The model never sees full schemas, so on a mistake we show it the real one.
            schema = truncate_to_tokens(json.dumps(tool.input_schema), 300)
            return f"Invalid arguments: {exc.message[:200]}. Expected schema: {schema}", connect_url

    try:
        token = await oauth_service.get_valid_access_token(db, employee_id)
    except MicrosoftAuthError:
        return "Microsoft is temporarily unavailable. Ask the employee to try again later.", connect_url
    if token is None:  # connection was lost since the start of this request
        link = await oauth_service.create_connect_url(db, employee_id, state["employee_email"])
        return "Microsoft 365 is not connected. A sign-in link was created and is added to your reply.", link

    started = time.perf_counter()
    try:
        text = await mcp_client.call_tool(settings.microsoft_mcp_url, token, name, arguments)
        status = "success"
    except McpError as exc:
        text, status = f"Tool failed: {exc}", "failure"
    await event_service.log_event(
        db,
        "tool_called",
        status,
        employee_id,
        {"tool": name, "argument_names": sorted(arguments)},  # names only, never values
        int((time.perf_counter() - started) * 1000),
    )
    return text, connect_url


# ---------- Node 5: output guardrails ----------
async def output_guardrails(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Put real values back, check the reply for leaks, add the sign-in link if there is one."""
    db, runtime = _deps(config)
    reply = state["vault"].restore(state.get("answer") or FALLBACK_REPLY)

    rail = await runtime.rails.check_output(reply)
    if rail:
        logger.warning("Reply blocked by '%s' (employee %s)", rail, state["employee_id"])
        await event_service.log_event(db, "chat_blocked_output", "failure", state["employee_id"], {"rail": rail})
        return {"answer": BLOCKED_OUTPUT_REPLY, "history_answer": BLOCKED_OUTPUT_REPLY}

    if not state.get("connect_url"):
        return {"answer": reply, "history_answer": reply}
    link_text = (
        f"\n\nSign in to Microsoft (this link works for {settings.oauth_state_ttl_minutes} minutes):\n"
        f"{state['connect_url']}"
    )
    # The link goes to the employee but is not saved in history (it is single-use).
    return {"answer": reply + link_text, "history_answer": reply + "\n[A sign-in link was sent here; it has expired by now]"}


# ---------- Node 6: save ----------
async def save_reply(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Store the messages and write the audit record."""
    db, _ = _deps(config)
    employee_id = state["employee_id"]
    await message_service.save_exchange(db, employee_id, state["user_message"], state["history_answer"])
    await event_service.log_event(
        db,
        "chat_completed",
        employee_id=employee_id,
        details={
            "model_calls": state["model_calls"],
            "input_tokens": state["input_tokens"],
            "output_tokens": state["output_tokens"],
            "tool_calls": state["tool_calls"],
        },
        duration_ms=int((time.perf_counter() - state["started_at"]) * 1000),
    )
    return {}

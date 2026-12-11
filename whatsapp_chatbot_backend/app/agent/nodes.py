import asyncio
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
    OFF_SCOPE_REPLY,
    CONNECT_TOOL,
    FALLBACK_REPLY,
    FIND_EMPLOYEE_TOOL,
    RETRY_NOTICE,
    TOOL_LIMIT_REPLY,
    TOOL_RESULT_REMOVED,
    UNAVAILABLE_REPLY,
    WEB_SEARCH_TOOL,
    build_prompt,
)
from app.agent import content_screen
from app.agent.skills import active_instructions
from app.agent.state import AgentState
from app.agent.tools import get_mcp_tools
from app.core.config import settings
from app.core.exceptions import McpError, MicrosoftAuthError, TavilyError
from app.core.pii import PiiVault
from app.core.progress import on_activity
from app.core.tokens import estimate_tokens, truncate_to_tokens
from app.integrations import mcp_client
from app.schemas.agent import ModelDecision, ToolSpec
from app.services import action_service, briefing_service, employee_service, event_service, message_service, oauth_service
from app.services.action_types import ACTIONS, ActionType

if TYPE_CHECKING:
    from app.agent.runtime import AgentRuntime

logger = logging.getLogger(__name__)

MODEL_ATTEMPTS = 2  # one retry if the model does not return valid JSON
SEARCH_TOOLS = {"search_emails", "web_search"}  # shown to the employee as "searching"


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def timed(stage: str, node):
    """Wrap a graph node so the time it takes is added to state["timings"] under `stage` (a stage that runs
    several times, such as the model call, adds up)."""

    async def wrapper(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
        started = time.perf_counter()
        out = await node(state, config)
        timings = dict(state.get("timings", {}))
        for key, ms in {**out.get("timings", {}), stage: _ms(started)}.items():
            timings[key] = timings.get(key, 0) + ms
        return {**out, "timings": timings}

    return wrapper


def _deps(config: RunnableConfig) -> tuple[AsyncSession, "AgentRuntime"]:
    configurable = config["configurable"]
    return configurable["db"], configurable["runtime"]


# ---------- Node 1: input guardrails ----------
async def input_guardrails(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """NeMo rails, then the decision router. A blocked message never reaches the model."""
    db, runtime = _deps(config)
    employee_id = state["employee_id"]
    masked = await state["vault"].mask(state["user_message"])  # the model rails and the router only see masked text
    started = time.perf_counter()
    rail = await runtime.rails.check_input(state["user_message"], masked)
    timings = {"rails_in": _ms(started)}
    if rail is None and (_is_confirm_reply(state) or briefing_service.command(state["user_message"])):
        # CONFIRM / CANCEL (typed, or a button tap) answers a saved draft, and "stop briefing" is a setting. They are not
        # questions, so the router must not judge their scope: it would refuse them as off-topic.
        return {"blocked": False, "masked_message": masked, "route_tier": "agent", "timings": timings}
    if rail is None:
        started = time.perf_counter()
        route = await runtime.router.route(masked)
        timings["router"] = _ms(started)
        if await _answers_a_question(db, employee_id) or await action_service.has_pending(db, employee_id):
            # "Priya", "3pm", "no", or "make the body shorter" (a draft is waiting): the router sees one message with
            # no context, so a reply to the assistant looks off-topic. Such a reply is never refused for scope and
            # always gets the full model.
            route.tier = "agent"
            if route.block_reason == "off_scope":
                route.block_reason = None
        if route.verdict is not None:  # numbers only, never the message
            v = route.verdict
            details = {
                "injection": round(v.injection, 3), "abusive": round(v.abusive, 3), "write": round(v.write, 3),
                "scope": v.scope, "effort": v.effort, "tier": route.tier, "block": route.block_reason,
            }
            await event_service.log_event(db, "decision_route", "success", employee_id, details)
        if route.block_reason is None:
            return {"blocked": False, "masked_message": masked, "route_tier": route.tier, "timings": timings}
        rail = f"decision_router:{route.block_reason}"
    logger.warning("Input blocked by '%s' (employee %s)", rail, employee_id)
    await event_service.log_event(db, "chat_blocked_input", "failure", employee_id, {"rail": rail})
    return {"blocked": True, "answer": _blocked_reply(rail)}


def _blocked_reply(rail: str) -> str:
    if rail == "decision_router:off_scope":
        return OFF_SCOPE_REPLY
    if rail.endswith(":unavailable"):
        return UNAVAILABLE_REPLY
    return BLOCKED_INPUT_REPLY


async def _answers_a_question(db: AsyncSession, employee_id: int) -> bool:
    """True when the assistant's last reply asked something (ended with a question mark)."""
    last = await message_service.last_reply(db, employee_id)
    return bool(last) and last.rstrip().endswith("?")


def _is_confirm_reply(state: AgentState) -> bool:
    return state.get("button_action_id") is not None or action_service.classify_reply(state["user_message"]) is not None


# ---------- Node 2: confirm or cancel a waiting draft ----------
async def check_pending(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """If the employee replies CONFIRM or CANCEL to a saved draft, handle it here, without the model."""
    db, _ = _deps(config)
    if switch := briefing_service.command(state["user_message"]):  # "stop briefing" / "start briefing"
        message = await briefing_service.set_opted_out(db, state["employee_id"], switch == "stop")
        return {"pending_handled": True, "answer": message, "history_answer": message}
    decision = action_service.classify_reply(state["user_message"])
    message = None
    if decision:
        message = await action_service.resolve(db, state["employee_id"], decision, state.get("button_action_id"))
    if message is None:
        return {"pending_handled": False}
    return {"pending_handled": True, "answer": message, "history_answer": message}


# ---------- Node 3: load context ----------
async def load_context(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Load summary + history, check the Microsoft connection, list allowed tools. All text is masked."""
    db, runtime = _deps(config)
    employee_id = state["employee_id"]
    vault = state["vault"]

    tools = [CONNECT_TOOL]
    if runtime.tavily is not None:
        tools.append(WEB_SEARCH_TOOL)
    token = None
    try:
        token = await oauth_service.get_valid_access_token(db, employee_id)  # None = not connected
    except MicrosoftAuthError:
        logger.warning("Could not refresh Microsoft token for employee %s", employee_id)
    tool_list = asyncio.create_task(get_mcp_tools(employee_id, token)) if token else None  # network: overlaps masking
    if token:
        tools.append(FIND_EMPLOYEE_TOOL)

    context = await message_service.get_context(db, employee_id)
    recent, tokens_used = [], 0
    for message in reversed(context.messages[-settings.agent_history_messages :]):  # newest first, stop at the budget
        tokens_used += estimate_tokens(message.content)
        if tokens_used > settings.agent_max_context_tokens:
            break
        recent.append(message)
    history = [
        f"{'Employee' if m.role == 'user' else 'Assistant'}: {await vault.mask(m.content)}"
        for m in reversed(recent)
    ]

    if tool_list:
        try:
            allowed, writable = await tool_list
            tools += allowed
            # For every write tool that is turned on, the model gets a "propose" tool: it can only save a draft.
            tools += [spec.tool for spec in ACTIONS.values() if spec.mcp_tool in writable]
        except McpError:
            await event_service.log_event(db, "mcp_list_tools_failed", "failure", employee_id)

    return {
        "masked_message": state.get("masked_message") or await vault.mask(state["user_message"]),
        "summary": await vault.mask(context.summary) if context.summary else None,
        "history": history,
        "microsoft_state": _microsoft_state(token is not None, tools),
        "skills": active_instructions({t.name for t in tools}),
        "tools": tools,
    }


def _microsoft_state(connected: bool, tools: list) -> str:
    """Connected with no Microsoft tools (server rejected us, or none allowed) must not trigger a new sign-in."""
    if not connected:
        return "not_connected"
    has_microsoft_tools = any(t.source == "mcp" or t.name in ACTIONS for t in tools)
    return "connected" if has_microsoft_tools else "connected_no_tools"


# ---------- Node 4: call the model ----------
async def call_model(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Ask the model (Claude via LiteLLM, Domo as fallback) what to do next: call a tool, or give the final answer."""
    _, runtime = _deps(config)
    prompt = build_prompt(
        skills=state["skills"],
        microsoft_state=state["microsoft_state"],
        summary=state["summary"],
        history=state["history"],
        user_message=state["masked_message"],
        scratchpad=state["scratchpad"],
        data_tag=state.get("data_tag", "untrusted-data"),
    )

    usage = {
        "model_calls": state["model_calls"],
        "input_tokens": state["input_tokens"],
        "output_tokens": state["output_tokens"],
    }
    decision = None
    for _ in range(MODEL_ATTEMPTS):
        result = await runtime.llm.generate(prompt, state.get("route_tier", "agent"))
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


# ---------- Node 5: run a tool ----------
async def run_tool(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Run the tool the model chose, after our own checks. The model never sees tokens or employee ids."""
    db, runtime = _deps(config)
    employee_id = state["employee_id"]
    vault = state["vault"]
    decision = state["decision"]
    name = decision.tool
    connect_url = state.get("connect_url")
    confirmation_text = state.get("confirmation_text")
    confirmation_action_id = state.get("confirmation_action_id")
    seen_ids = list(state.get("seen_ids", []))
    from_outside = False  # True when the result holds text written by someone else (an email, a chat, an invite)

    tool = next((t for t in state["tools"] if t.name == name), None)
    if tool is None:  # not on the allowlist, or does not exist
        await event_service.log_event(db, "tool_rejected", "failure", employee_id, {"tool": name})
        observation = f"Tool '{name}' is not available. Use only the listed tools."
    else:
        if name in SEARCH_TOOLS and (notify := on_activity.get()):
            await notify("search")  # the channel can show it (WhatsApp: a 🔍 reaction)
        arguments = vault.restore_value(decision.arguments)  # placeholders back to real values
        if problem := _unknown_id(arguments, seen_ids):
            observation = problem
        elif name in ACTIONS:
            observation, drafted = await _propose(db, employee_id, ACTIONS[name], arguments)
            if drafted:  # (preview text, id of the saved draft)
                confirmation_text, confirmation_action_id = drafted
        elif name == FIND_EMPLOYEE_TOOL.name:
            observation = await _find_employee(db, state, arguments)
        elif name == WEB_SEARCH_TOOL.name:
            observation = await _run_web_search(runtime, db, employee_id, tool, arguments)
            observation = await _screen_observation(runtime, db, employee_id, name, observation)
            from_outside = True
        elif name == CONNECT_TOOL.name:
            connect_url = await oauth_service.create_connect_url(db, employee_id, state["employee_email"])
            observation = (
                "A Microsoft sign-in link was created. It is added to your reply automatically; "
                "do not write it yourself. Tell the employee to open it within "
                f"{settings.oauth_state_ttl_minutes} minutes."
            )
        else:
            observation, connect_url = await _run_mcp_tool(db, state, name, arguments, connect_url)
            observation = await _screen_observation(runtime, db, employee_id, name, observation)
            seen_ids += _collect_ids(observation)
            from_outside = True

    started = time.perf_counter()
    observation = await _finish_observation(
        runtime, db, employee_id, vault, name, observation, state.get("data_tag", "untrusted-data") if from_outside else None
    )
    inspect_ms = _ms(started) if from_outside else 0
    arguments_shown = json.dumps(decision.arguments, ensure_ascii=False)
    return {
        "timings": {"inspect": inspect_ms},
        "scratchpad": [*state["scratchpad"], f"[{state['tool_calls'] + 1}] {name}({arguments_shown}) ->\n{observation}"],
        "tool_calls": state["tool_calls"] + 1,
        "connect_url": connect_url,
        "confirmation_text": confirmation_text,
        "confirmation_action_id": confirmation_action_id,
        "seen_ids": seen_ids,
        "decision": None,
    }


async def _find_employee(db: AsyncSession, state: AgentState, arguments: dict[str, Any]) -> str:
    """Look a colleague up in the employees table by name. The employee never has to type an email address."""
    name = arguments.get("name")
    if not isinstance(name, str) or not name.strip():
        return "Invalid arguments: name must be the colleague's name."
    name = name.strip()[:100]
    if name.lower() in {"me", "myself", "my", "i", "self"}:  # the employee themself
        return json.dumps([{"name": "you", "email": state["employee_email"]}])
    matches = await employee_service.find_colleagues(db, name)
    if not matches:
        return f"No colleague named '{name}' was found in the company directory. Ask the employee for the full name."
    if len(matches) > employee_service.MAX_MATCHES:
        return f"More than {employee_service.MAX_MATCHES} colleagues match '{name}'. Ask the employee for the full name."
    return json.dumps([{"name": m.name, "email": m.email} for m in matches], ensure_ascii=False)


ID_ARGUMENTS = ("message_id", "message_ids", "chat_id", "event_id")


def _collect_ids(observation: str) -> list[str]:
    """The ids (mails, chats) a tool result contains: only these may be used in later tool calls."""
    try:
        data = json.loads(observation)
    except ValueError:
        return []
    items = data if isinstance(data, list) else [data]
    return [i["id"] for i in items if isinstance(i, dict) and isinstance(i.get("id"), str)]


def _unknown_id(arguments: dict[str, Any], seen_ids: list[str]) -> str | None:
    """The model must take ids from a tool result in THIS request, never from memory or the chat history."""
    for name in ID_ARGUMENTS:
        value = arguments.get(name)
        values = value if isinstance(value, list) else [value]  # message_ids is a list
        if any(v is not None and v not in seen_ids for v in values):
            return f"Invalid {name}: use an id from a list or search result in this request. Call that tool first."
    return None


async def _propose(
    db: AsyncSession, employee_id: int, spec: ActionType, arguments: dict[str, Any]
) -> tuple[str, tuple[str, int] | None]:
    """Check the model's details and SAVE them as a draft. Nothing is created or sent yet.

    Returns (text for the model, (preview text, draft id)). The draft is None if the details were not valid.
    """
    try:
        preview, action_id = await action_service.propose(db, employee_id, spec, arguments)
    except action_service.ActionInvalid as exc:
        return str(exc), None
    observation = (
        "The draft is saved but NOT done yet. The exact details and the Confirm/Cancel buttons are "
        "added to your reply automatically. Answer with ONE short sentence asking the employee to review "
        "and confirm. Do NOT repeat the details and do NOT say it is done or sent."
    )
    return observation, (preview, action_id)


async def _screen_observation(
    runtime: "AgentRuntime", db: AsyncSession, employee_id: int, tool: str, observation: str
) -> str:
    """Remove text in a tool result that looks like instructions to the assistant (e.g. inside an email).

    The same NeMo rail that checks the employee's message is used. For a list, only the bad items are removed.
    """
    removed = 0
    try:
        data = json.loads(observation)
    except ValueError:
        data = None

    if isinstance(data, list):
        kept = []
        for item in data:
            if await _looks_like_instructions(runtime, json.dumps(item, ensure_ascii=False)):
                removed += 1
                item = {"removed": TOOL_RESULT_REMOVED}
            kept.append(item)
        result = json.dumps(kept, ensure_ascii=False) if removed else observation
    elif await _looks_like_instructions(runtime, observation):
        removed, result = 1, TOOL_RESULT_REMOVED
    else:
        result = observation

    if removed:
        logger.warning("Tool result screened: %d item(s) removed from '%s' (employee %s)", removed, tool, employee_id)
        await event_service.log_event(db, "tool_result_blocked", "failure", employee_id, {"tool": tool, "removed": removed})
    return result


async def _looks_like_instructions(runtime: "AgentRuntime", text: str) -> bool:
    """Fast checks, no network: the NeMo regex rails and the patterns written for text from outside."""
    return bool(await runtime.rails.check_input(text, models=False) or content_screen.suspicious(text))


async def _finish_observation(
    runtime: "AgentRuntime", db: AsyncSession, employee_id: int, vault: PiiVault, tool: str, observation: str,
    data_tag: str | None,
) -> str:
    """Mask a tool result and cut it to the size limit. JSON results are masked value by value.

    `data_tag` is set for text written by someone else: it is checked by the Jev model (one call for the whole
    result) and then wrapped in the request's secret tag, so the model reads it as data.
    """
    try:
        data = json.loads(observation)
    except ValueError:  # plain text
        masked: Any = await vault.mask(truncate_to_tokens(observation, settings.agent_tool_result_max_tokens))
    else:
        masked = await vault.mask_value(data)
    if data_tag is not None and settings.content_inspection_mode != "off":
        masked = await _inspect(runtime, db, employee_id, tool, masked)
    text = masked if isinstance(masked, str) else json.dumps(masked, ensure_ascii=False)
    text = truncate_to_tokens(text, settings.agent_tool_result_max_tokens)
    return content_screen.wrap(text, data_tag) if data_tag is not None else text


async def _inspect(runtime: "AgentRuntime", db: AsyncSession, employee_id: int, tool: str, masked: Any) -> Any:
    """Ask the Jev model whether this (masked) result contains instructions aimed at the assistant.

    One call covers the whole result. Only if it says yes is each item of a list checked on its own, so one bad
    email removes just itself. If no single item can be blamed, the whole result is removed.
    """
    text = masked if isinstance(masked, str) else json.dumps(masked, ensure_ascii=False)
    if len(text) < 40:  # nothing there to hide an instruction in
        return masked
    limit = settings.content_inspection_threshold
    score = await runtime.router.inspect(truncate_to_tokens(text, settings.agent_tool_result_max_tokens))
    if score is None and settings.guardrail_fail_mode == "closed" and settings.content_inspection_mode == "enforce":
        logger.warning("Content inspection unavailable, tool result from '%s' dropped (fail closed)", tool)
        return TOOL_RESULT_REMOVED
    if score is None or score < limit:
        return masked

    flagged: list[bool] | None = None
    if isinstance(masked, list) and len(masked) > 1:
        scores = await asyncio.gather(*(runtime.router.inspect(json.dumps(i, ensure_ascii=False)) for i in masked))
        flagged = [s is not None and s >= limit for s in scores]
        if not any(flagged):
            flagged = None
    removed = sum(flagged) if flagged else 1
    enforcing = settings.content_inspection_mode == "enforce"
    logger.warning(
        "Tool result from '%s' looks like instructions to the assistant: %d item(s) %s (employee %s)",
        tool, removed, "removed" if enforcing else "noted (log mode)", employee_id,
    )
    await event_service.log_event(
        db, "tool_result_blocked" if enforcing else "tool_result_flagged", "failure", employee_id,
        {"tool": tool, "removed": removed, "by": "model", "score": round(score, 2)},
    )
    if not enforcing:
        return masked
    if flagged:
        return [{"removed": TOOL_RESULT_REMOVED} if bad else item for item, bad in zip(masked, flagged)]
    return TOOL_RESULT_REMOVED


def _validate_arguments(tool: ToolSpec, arguments: dict[str, Any]) -> str | None:
    """Validate tool arguments against `tool.input_schema`. Returns an error string or None."""
    if not tool.input_schema:
        return None
    try:
        validate(arguments, tool.input_schema)
    except ArgumentsInvalid as exc:
        # The model never sees full schemas, so on a mistake we show it the real one.
        schema = truncate_to_tokens(json.dumps(tool.input_schema), 300)
        return f"Invalid arguments: {exc.message[:200]}. Expected schema: {schema}"
    return None


async def _run_web_search(
    runtime: "AgentRuntime", db: AsyncSession, employee_id: int, tool: ToolSpec, arguments: dict[str, Any]
) -> str:
    """Run a Tavily web search and log the count only (never raw queries or web content)."""
    if problem := _validate_arguments(tool, arguments):
        return problem
    if runtime.tavily is None:
        return "Web search is not enabled."
    try:
        results = await runtime.tavily.search(
            query=arguments["query"],
            max_results=arguments.get("max_results"),
            topic=arguments.get("topic", "general"),
            include_domains=arguments.get("include_domains"),
        )
    except TavilyError as exc:
        await event_service.log_event(db, "web_search", "failure", employee_id, {"reason": str(exc)[:200]})
        return f"Web search failed: {exc}"
    await event_service.log_event(db, "web_search", "success", employee_id, {"results": len(results)})
    return json.dumps(results, ensure_ascii=False) if results else "No web results found."


async def _run_mcp_tool(
    db: AsyncSession, state: AgentState, name: str, arguments: dict[str, Any], connect_url: str | None
) -> tuple[str, str | None]:
    """Call one MCP tool as this employee. Returns (text for the model, sign-in link if one was made)."""
    employee_id = state["employee_id"]
    tool = next(t for t in state["tools"] if t.name == name)

    if problem := _validate_arguments(tool, arguments):
        return problem, connect_url

    try:
        token = await oauth_service.get_valid_access_token(db, employee_id)
    except MicrosoftAuthError:
        return "Microsoft is temporarily unavailable. Ask the employee to try again later.", connect_url
    if token is None:  # connection was lost since the start of this request
        link = await oauth_service.create_connect_url(db, employee_id, state["employee_email"])
        return "Microsoft 365 is not connected. A sign-in link was created and is added to your reply.", link

    try:  # the call is audited in the mcp_events table by the MCP client
        text = await mcp_client.call_tool(settings.microsoft_mcp_url, token, name, arguments)
    except McpError as exc:
        text = f"Tool failed: {exc}"
    return text, connect_url


# ---------- Node 6: output guardrails ----------
async def output_guardrails(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Put real values back, check the reply for leaks, add the sign-in link or the confirmation text."""
    db, runtime = _deps(config)
    masked_reply = state.get("answer") or FALLBACK_REPLY
    reply = state["vault"].restore(masked_reply)

    rail = await runtime.rails.check_output(reply, masked_reply, state.get("masked_message") or ".")
    if rail:
        logger.warning("Reply blocked by '%s' (employee %s)", rail, state["employee_id"])
        await event_service.log_event(db, "chat_blocked_output", "failure", state["employee_id"], {"rail": rail})
        # Nothing else is sent with a blocked reply: no link, no Confirm/Cancel buttons.
        return {
            "answer": BLOCKED_OUTPUT_REPLY,
            "history_answer": BLOCKED_OUTPUT_REPLY,
            "connect_url": None,
            "confirmation_text": None,
            "confirmation_action_id": None,
        }

    answer, history = reply, reply
    if state.get("confirmation_text"):
        # Our text replaces the model's: the details appear once, exactly as saved in the draft.
        # The channel adds the Confirm / Cancel buttons for this draft.
        answer = history = state["confirmation_text"]
    if state.get("connect_url"):
        # The channel shows the link as a button. It is single-use, so history only notes that it was sent.
        history += "\n[A sign-in link was sent here; it has expired by now]"
    return {"answer": answer, "history_answer": history}


# ---------- Node 7: save ----------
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
            "timings_ms": state.get("timings", {}),
        },
        duration_ms=int((time.perf_counter() - state["started_at"]) * 1000),
    )
    return {}

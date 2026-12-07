import secrets
import time
from typing import TYPE_CHECKING

from langgraph.graph import END, START, StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import nodes
from app.agent.state import AgentState
from app.core.audit_context import AuditScope, audit_scope
from app.core.pii import PiiVault
from app.schemas.reply import AgentReply

if TYPE_CHECKING:
    from app.agent.runtime import AgentRuntime

RECURSION_LIMIT = 40  # LangGraph safety net; our own limit is AGENT_MAX_TOOL_CALLS


def build_graph():
    """Wire the nodes together:

    input_guardrails -> check_pending -> load_context -> call_model <-> run_tool
                              |                              |
                              +---------> save_reply <- output_guardrails
    """
    graph = StateGraph(AgentState)
    graph.add_node("input_guardrails", nodes.timed("input", nodes.input_guardrails))
    graph.add_node("check_pending", nodes.timed("pending", nodes.check_pending))
    graph.add_node("load_context", nodes.timed("context", nodes.load_context))
    graph.add_node("call_model", nodes.timed("model", nodes.call_model))
    graph.add_node("run_tool", nodes.timed("tools", nodes.run_tool))
    graph.add_node("output_guardrails", nodes.timed("rails_out", nodes.output_guardrails))
    graph.add_node("save_reply", nodes.save_reply)

    graph.add_edge(START, "input_guardrails")
    graph.add_conditional_edges(
        "input_guardrails",
        lambda state: "stop" if state["blocked"] else "continue",
        {"stop": END, "continue": "check_pending"},  # a blocked message is not saved
    )
    graph.add_conditional_edges(
        "check_pending",
        lambda state: "handled" if state["pending_handled"] else "agent",
        {"handled": "save_reply", "agent": "load_context"},  # CONFIRM/CANCEL never reaches the model
    )
    graph.add_edge("load_context", "call_model")
    graph.add_conditional_edges(
        "call_model",
        lambda state: "tool" if state.get("decision") else "answer",
        {"tool": "run_tool", "answer": "output_guardrails"},
    )
    graph.add_edge("run_tool", "call_model")
    graph.add_edge("output_guardrails", "save_reply")
    graph.add_edge("save_reply", END)
    return graph.compile()


async def run_agent(
    runtime: "AgentRuntime",
    db: AsyncSession,
    employee_id: int,
    employee_email: str,
    message: str,
    button_action_id: int | None = None,
) -> AgentReply:
    """Run one employee message through the graph.

    `button_action_id` is set when the employee tapped Confirm or Cancel under a specific saved draft.
    """
    vault = PiiVault(runtime.detector)
    initial: AgentState = {
        "employee_id": employee_id,
        "employee_email": employee_email,
        "started_at": time.perf_counter(),
        "user_message": message,
        "vault": vault,
        "data_tag": f"untrusted-{secrets.token_hex(4)}",
        "scratchpad": [],
        "seen_ids": [],
        "tool_calls": 0,
        "connect_url": None,
        "confirmation_text": None,
        "confirmation_action_id": None,
        "button_action_id": button_action_id,
        "model_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
    }
    scope = audit_scope.set(AuditScope(employee_id, vault))  # lets the MCP client audit each call by itself
    try:
        result = await runtime.graph.ainvoke(
            initial,
            config={"configurable": {"db": db, "runtime": runtime}, "recursion_limit": RECURSION_LIMIT},
        )
    finally:
        audit_scope.reset(scope)
    return AgentReply(
        text=result["answer"],
        blocked=bool(result.get("blocked")),
        link_url=result.get("connect_url"),
        action_id=result.get("confirmation_action_id"),
    )

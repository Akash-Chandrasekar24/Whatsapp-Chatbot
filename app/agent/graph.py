import time
from typing import TYPE_CHECKING

from langgraph.graph import END, START, StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import nodes
from app.agent.state import AgentState
from app.core.pii import PiiVault

if TYPE_CHECKING:
    from app.agent.runtime import AgentRuntime

RECURSION_LIMIT = 40  # LangGraph safety net; our own limit is AGENT_MAX_TOOL_CALLS


def build_graph():
    """Wire the nodes together:

    input_guardrails -> load_context -> call_model <-> run_tool
                                            |
                                  output_guardrails -> save_reply
    """
    graph = StateGraph(AgentState)
    graph.add_node("input_guardrails", nodes.input_guardrails)
    graph.add_node("load_context", nodes.load_context)
    graph.add_node("call_model", nodes.call_model)
    graph.add_node("run_tool", nodes.run_tool)
    graph.add_node("output_guardrails", nodes.output_guardrails)
    graph.add_node("save_reply", nodes.save_reply)

    graph.add_edge(START, "input_guardrails")
    graph.add_conditional_edges(
        "input_guardrails",
        lambda state: "stop" if state["blocked"] else "continue",
        {"stop": END, "continue": "load_context"},  # a blocked message is not saved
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
    runtime: "AgentRuntime", db: AsyncSession, employee_id: int, employee_email: str, message: str
) -> str:
    """Run one employee message through the graph and return the reply."""
    initial: AgentState = {
        "employee_id": employee_id,
        "employee_email": employee_email,
        "started_at": time.perf_counter(),
        "user_message": message,
        "vault": PiiVault(runtime.detector),
        "scratchpad": [],
        "tool_calls": 0,
        "connect_url": None,
        "model_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
    }
    result = await runtime.graph.ainvoke(
        initial,
        config={"configurable": {"db": db, "runtime": runtime}, "recursion_limit": RECURSION_LIMIT},
    )
    return result["answer"]

from typing import TypedDict

from app.core.pii import PiiVault
from app.schemas.agent import ModelDecision, ToolSpec


class AgentState(TypedDict, total=False):
    """Data passed from node to node. Each node returns only the keys it changes."""

    # Who is asking (set by the route from the verified phone number, never by the model)
    employee_id: int
    employee_email: str
    started_at: float
    timings: dict[str, int]  # milliseconds spent per stage, saved with the chat_completed event

    # The message
    user_message: str  # real text, as the employee wrote it
    masked_message: str  # same text with PII replaced by placeholders (this goes to the model)
    route_tier: str  # "agent" (Sonnet) or "light" (Haiku), chosen by the decision router
    vault: PiiVault  # placeholder <-> real value, for this request only

    # Context for the model (all masked)
    summary: str | None
    history: list[str]
    microsoft_state: str  # "not_connected", "connected", or "connected_no_tools"
    skills: list[str]  # short usage rules shown to the model (replaces full tool descriptions)
    tools: list[ToolSpec]  # full tool definitions, kept by us only to validate the model's calls

    # Tool loop
    decision: ModelDecision | None
    data_tag: str  # random for each request: marks text from outside (emails, chats) in the prompt
    scratchpad: list[str]  # masked tool results so far
    seen_ids: list[str]  # mail and chat ids returned by tools in this request: the only ids the model may use
    tool_calls: int
    connect_url: str | None  # sign-in link, added to the reply by our code (never by the model)
    confirmation_text: str | None  # draft details, written by our code from the saved draft
    confirmation_action_id: int | None  # the saved draft: the channel shows Confirm / Cancel buttons for it
    button_action_id: int | None  # set when the employee tapped Confirm / Cancel under a specific draft
    pending_handled: bool  # True when the message was a CONFIRM/CANCEL for a saved draft

    # Result
    answer: str | None  # what the employee will see
    history_answer: str  # what is saved in history (same, without the single-use sign-in link)
    blocked: bool

    # Usage counters for the audit log
    model_calls: int
    input_tokens: int
    output_tokens: int

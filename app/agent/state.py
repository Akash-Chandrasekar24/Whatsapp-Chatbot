from typing import TypedDict

from app.core.pii import PiiVault
from app.schemas.agent import ModelDecision, ToolSpec


class AgentState(TypedDict, total=False):
    """Data passed from node to node. Each node returns only the keys it changes."""

    # Who is asking (set by the route from the verified phone number, never by the model)
    employee_id: int
    employee_email: str
    started_at: float

    # The message
    user_message: str  # real text, as the employee wrote it
    masked_message: str  # same text with PII replaced by placeholders (this goes to the model)
    vault: PiiVault  # placeholder <-> real value, for this request only

    # Context for the model (all masked)
    summary: str | None
    history: list[str]
    microsoft_connected: bool
    skills: list[str]  # short usage rules shown to the model (replaces full tool descriptions)
    tools: list[ToolSpec]  # full tool definitions, kept by us only to validate the model's calls

    # Tool loop
    decision: ModelDecision | None
    scratchpad: list[str]  # masked tool results so far
    tool_calls: int
    connect_url: str | None  # sign-in link, added to the reply by our code (never by the model)

    # Result
    answer: str | None  # what the employee will see
    history_answer: str  # what is saved in history (same, without the single-use sign-in link)
    blocked: bool

    # Usage counters for the audit log
    model_calls: int
    input_tokens: int
    output_tokens: int

from dataclasses import dataclass


@dataclass
class AgentReply:
    """What the agent wants to send back. The channel decides how to show it."""

    text: str  # the message the employee reads
    blocked: bool = False  # the input rail refused the employee's message
    link_url: str | None = None  # a Microsoft sign-in link: shown as a button
    action_id: int | None = None  # a saved draft waiting for a decision: shown with Confirm / Cancel buttons

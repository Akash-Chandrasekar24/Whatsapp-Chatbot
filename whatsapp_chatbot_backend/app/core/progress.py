from collections.abc import Awaitable, Callable
from contextvars import ContextVar

# Set per message by the channel (WhatsApp). The agent calls it to say what it is doing, e.g. "search".
# None = nobody is listening, so the agent stays channel-agnostic.
on_activity: ContextVar[Callable[[str], Awaitable[None]] | None] = ContextVar("on_activity", default=None)

import logging
import os

from fastmcp import FastMCP

from server.caller_auth import CallerAuth
from server.cancel_event import cancel_event
from server.create_event import create_event
from server.get_event import get_event
from server.get_chat import get_chat
from server.list_chats import list_chats
from server.list_events import list_events
from server.list_recent_emails import list_recent_emails
from server.list_unread_chats import list_unread_chats
from server.list_unread_emails import list_unread_emails
from server.read_chat_messages import read_chat_messages
from server.read_email import read_email
from server.read_emails import read_emails
from server.search_emails import search_emails
from server.send_chat_message import send_chat_message
from server.send_email import send_email
from server.update_event import update_event

READ_ONLY = {"read_only_hint": True}
# These change data. The backend only calls them after the employee confirms a saved draft.
WRITES = {"read_only_hint": False, "destructive_hint": False}

WRITE_TOOLS = {"send_email", "create_event", "update_event", "cancel_event", "send_chat_message"}  # the tools registered with WRITES below

mcp = FastMCP("whatsapp-chatbot-mcp")

# Outlook mail
mcp.tool(list_unread_emails, annotations=READ_ONLY)
mcp.tool(list_recent_emails, annotations=READ_ONLY)
mcp.tool(search_emails, annotations=READ_ONLY)
mcp.tool(read_email, annotations=READ_ONLY)
mcp.tool(read_emails, annotations=READ_ONLY)
mcp.tool(send_email, annotations=WRITES)

# Calendar
mcp.tool(list_events, annotations=READ_ONLY)
mcp.tool(get_event, annotations=READ_ONLY)  # used by our backend to show what a change would affect
mcp.tool(create_event, annotations=WRITES)
mcp.tool(update_event, annotations=WRITES)
mcp.tool(cancel_event, annotations={"read_only_hint": False, "destructive_hint": True})

# Teams chats (work or school accounts only)
mcp.tool(list_chats, annotations=READ_ONLY)
mcp.tool(list_unread_chats, annotations=READ_ONLY)  # used by the daily briefing
mcp.tool(get_chat, annotations=READ_ONLY)
mcp.tool(read_chat_messages, annotations=READ_ONLY)
mcp.tool(send_chat_message, annotations=WRITES)

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
    host = os.getenv("MCP_HOST", "127.0.0.1")
    mcp.add_middleware(CallerAuth.from_env(WRITE_TOOLS, host))  # only our backend may call, and only for approved calls
    mcp.run(
        transport="http",
        host=host,
        port=int(os.getenv("MCP_PORT", "8080")),
        show_banner=False,
    )

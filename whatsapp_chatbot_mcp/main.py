import os

from fastmcp import FastMCP

from server.create_event import create_event
from server.get_chat import get_chat
from server.list_chats import list_chats
from server.list_events import list_events
from server.list_recent_emails import list_recent_emails
from server.list_unread_emails import list_unread_emails
from server.read_chat_messages import read_chat_messages
from server.read_email import read_email
from server.search_emails import search_emails
from server.send_chat_message import send_chat_message
from server.send_email import send_email

READ_ONLY = {"read_only_hint": True}
# These change data. The backend only calls them after the employee confirms a saved draft.
WRITES = {"read_only_hint": False, "destructive_hint": False}

mcp = FastMCP("whatsapp-chatbot-mcp")

# Outlook mail
mcp.tool(list_unread_emails, annotations=READ_ONLY)
mcp.tool(list_recent_emails, annotations=READ_ONLY)
mcp.tool(search_emails, annotations=READ_ONLY)
mcp.tool(read_email, annotations=READ_ONLY)
mcp.tool(send_email, annotations=WRITES)

# Calendar
mcp.tool(list_events, annotations=READ_ONLY)
mcp.tool(create_event, annotations=WRITES)

# Teams chats (work or school accounts only)
mcp.tool(list_chats, annotations=READ_ONLY)
mcp.tool(get_chat, annotations=READ_ONLY)
mcp.tool(read_chat_messages, annotations=READ_ONLY)
mcp.tool(send_chat_message, annotations=WRITES)

if __name__ == "__main__":
    mcp.run(
        transport="http",
        host=os.getenv("MCP_HOST", "127.0.0.1"),
        port=int(os.getenv("MCP_PORT", "8080")),
        show_banner=False,
    )

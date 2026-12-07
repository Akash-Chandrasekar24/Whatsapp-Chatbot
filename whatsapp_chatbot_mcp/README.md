# MCP server

FastMCP server that gives the backend its tools for Outlook mail, Calendar and Teams chats, through Microsoft Graph.
It never holds a Microsoft credential: the backend passes the employee's own access token on every call.

## Run

```
uv run python main.py          # http://127.0.0.1:8080/mcp
```

| Variable | Meaning |
|---|---|
| `MCP_HOST`, `MCP_PORT` | where to listen (default 127.0.0.1 and 8080) |
| `MCP_SHARED_SECRET` | the secret that signs every backend call; must equal the backend's `MCP_SHARED_SECRET` |
| `MCP_AUTH_MODE` | `off`, `log` (default: record bad calls) or `enforce` (reject them). Listening on a non-local host requires `enforce`. |

## Tools

Read: `list_unread_emails`, `list_recent_emails`, `search_emails`, `read_email`, `read_emails` (up to 5 at once),
`list_events`, `get_event`, `list_chats`, `get_chat`, `read_chat_messages`.
Write (the backend only calls these after the employee confirms a saved draft): `send_email`, `create_event`,
`update_event`, `cancel_event`, `send_chat_message`.

## Code layout

`main.py` registers the tools. `server/` has one file per tool, plus `caller_auth.py` (checks the signature),
`graph.py` (the Microsoft Graph client), and small helpers (`validation.py`, `text.py`, `localtime.py`).

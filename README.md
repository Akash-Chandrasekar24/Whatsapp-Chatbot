# WhatsApp AI Chief of Staff

An employee messages a WhatsApp number. The assistant reads their Outlook mail, calendar and Teams chats (with
their own Microsoft sign-in), answers, and drafts actions such as an email or a meeting. A draft is only carried out
after the employee replies CONFIRM.

## Repository layout

```
whatsapp_chatbot_backend/   FastAPI service: WhatsApp webhook, LangGraph agent, guardrails, Neon Postgres
  app/                      the application code (see its README)
  litellm/                  LiteLLM proxy: model gateway, Domo adapter, optional MCP gateway
whatsapp_chatbot_mcp/       FastMCP server: the Outlook, Calendar and Teams tools (Microsoft Graph)
docs/architecture/          architecture diagrams (open the .html files in a browser)
```

## How it fits together

```
Employee -> WhatsApp Cloud API -> backend /webhook/whatsapp
                                    |  HMAC check, duplicate check, rate limit
                                    v
                                 agent (LangGraph, one tool per model reply)
                                    |-- guardrails: NeMo rails, decision router, PII masking, egress check
                                    |-- model calls -> LiteLLM proxy (:4000) -> Domo (Claude optional)
                                    |-- tool calls  -> MCP server (:8080), signed -> Microsoft Graph
                                    v
                                 Neon Postgres (history, drafts, audit; tokens encrypted with Fernet)
```

## Run it locally

You need Python 3.13, [uv](https://docs.astral.sh/uv/), a Neon Postgres database, and a Microsoft app registration.

1. **Backend settings**: `cd whatsapp_chatbot_backend`, copy `.env.example` to `.env`, fill it in.
2. **Database**: `uv run python -m app.db.init_db` (creates the tables).
3. **MCP server**: in `whatsapp_chatbot_mcp`, `uv run python main.py` (port 8080). See its README for the shared secret.
4. **LiteLLM proxy** (optional but recommended): `whatsapp_chatbot_backend\litellm\start_litellm.bat`.
5. **Backend**: in `whatsapp_chatbot_backend`, `uv run uvicorn app.main:app --port 8000`.
6. Point the WhatsApp webhook at `https://<your host>/webhook/whatsapp`.

## Admin dashboard

Set `ADMIN_PASSWORD` in the backend `.env`, then open `http://localhost:8000/admin`: uptime and downtime per component, request and
response-time metrics, employee management with CSV upload, the activity log and the architecture. Details are in the
backend README.

## Security design in one place

- The webhook is checked with the app secret (HMAC-SHA256); every MCP call is signed with a shared secret.
- Names and numbers are masked before any text reaches a model; real values come back only in the reply.
- Text the assistant reads from outside (emails, chats) is inspected and wrapped as data.
- Writes (send, create, update, cancel) only run after the employee confirms a saved draft.
- Microsoft tokens are stored encrypted. Chat data is **not yet** encrypted at rest; see
  `docs/architecture/storage-retention-plan.html` for the planned encryption and retention work.

## Architecture diagrams

| File | Shows |
|---|---|
| `docs/architecture/application-architecture.html` | the whole application in layers, with the admin dashboard and monitoring |
| `docs/architecture/system-architecture-numbered.html` | the system with numbered steps |
| `docs/architecture/low-level-architecture.html` | modules and functions, step by step |
| `docs/architecture/encryption-end-to-end.html` | where data is encrypted, masked and signed |
| `docs/architecture/storage-retention-plan.html` | the proposed encryption and retention work (not built) |

## Known gaps

Encrypting chat history and drafts, key rotation, the retention purge job, a reverse proxy in front of the webhook,
and `MCP_AUTH_MODE=enforce` are not done yet. Capacity measured with a fake model: about 15 messages in flight and
roughly 1.8 replies per second, limited by the database connection pool (5 plus 10 overflow).

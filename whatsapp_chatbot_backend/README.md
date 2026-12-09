# Backend

FastAPI service that receives WhatsApp messages, runs the agent, and replies.

## Run

```
uv run python -m app.db.init_db                 # create the tables (once)
uv run uvicorn app.main:app --port 8000
```

Settings are read from environment variables and `.env`; `.env.example` lists every key with a comment.
The app refuses to start with an unsafe configuration (see `app/core/startup_checks.py`).

## Code layout

```
app/
  main.py                  app start-up and shutdown
  api/routes/              HTTP endpoints: whatsapp_webhook, microsoft_auth, health
  agent/                   the agent
    graph.py               the LangGraph: input_guardrails -> check_pending -> load_context -> call_model <-> run_tool
                           -> output_guardrails -> save_reply
    nodes.py               what each graph node does
    prompts.py, skills/    the system prompt and one markdown skill per tool group
    guardrails/            NeMo Guardrails config and the Rails wrapper
    content_screen.py      patterns that spot instructions hidden in emails and chats
  services/                business logic: chat, WhatsApp, OAuth, drafts (action_*), summaries, audit
  integrations/            outside systems: WhatsApp, Microsoft sign-in, MCP, LiteLLM/Domo, decision router
  core/                    config, security (Fernet, HMAC), PII masking, egress check, rate limit, MCP signing
  models/, schemas/, db/   SQLAlchemy tables, Pydantic types, database session and init
  admin/static/            the admin dashboard pages (plain HTML, CSS and JS, GWC DATA.AI branding)
litellm/                   the LiteLLM proxy: config, Domo adapter, start_litellm.bat
```

## LiteLLM proxy

`litellm/start_litellm.bat` reads the backend `.env` and starts the proxy on port 4000 (Sonnet, Haiku and Domo
models; Domo is the fallback; optional MCP gateway). Set `LITELLM_BASE_URL=http://localhost:4000/v1` and
`LITELLM_API_KEY` in `.env` to use it. `start_litellm.bat check` only shows which settings were found.

## Daily briefing

Set `BRIEFING_ENABLED=true` and each connected employee gets one WhatsApp message a day at `BRIEFING_TIME` (08:30, weekdays):
today's meetings and, when Teams is set up (`Chat.Read`), their unread Teams chats. An employee turns it off with
"stop briefing" and back on with "start briefing". WhatsApp allows free text only within 24 hours of the employee's last
message, so for reliable delivery create an approved template with two variables and set `BRIEFING_TEMPLATE_NAME`.
Sent and failed briefings show in the dashboard's Activity log (`briefing_sent`, `briefing_failed`).

## Admin dashboard

Open `http://localhost:8000/admin`. It is **off** (404) until `ADMIN_PASSWORD` is set in `.env` (12+ characters in
production); `ADMIN_USERNAME` defaults to `admin`.

| Page | What it shows or does |
|---|---|
| Overview | overall health, uptime 24 h / 7 d, downtime, messages, success rate, response time, webhook calls, active users, tokens |
| Health & uptime | every component (app, Neon database, MCP, LiteLLM, Jev, Domo, WhatsApp API): status, uptime, downtime, an up/down timeline, incidents |
| LLM gateway | LiteLLM: models, limits, state, routing/retry/fallback settings, requests, failures and why, fallbacks, latency, tokens, estimated Claude cost, cache, MCP gateway and tool calls, and a "test every model" button (snapshots of the proxy's counters are kept in `gateway_samples`) |
| Traffic | webhook calls and agent messages over time, answer time, per-route counts, failures by type |
| Employees | search, add, edit, activate or deactivate, remove, CSV import (preview first), CSV export |
| Activity log | the audit events, filterable |
| Architecture | the application architecture diagram |

How the numbers come from: a background monitor probes each component every `MONITOR_INTERVAL_SECONDS` (60) and writes
`health_checks`; a middleware counts requests per route into `http_stats` (flushed every cycle). Both tables are created
on start and trimmed after `MONITOR_RETENTION_DAYS` (30). Uptime of the app itself counts a missing heartbeat as
downtime. Message counts and answer times come from the existing `events` table.

CSV import: first row = column names, required `employee_id, first_name, last_name, email`, optional `phone_number`
(digits with country code) and `is_active`. The dialog first shows what would happen and which lines have problems;
rows with problems are skipped and the rest are imported. Removing an employee also deletes their chat history, drafts
and Microsoft connection; audit events stay.

The dashboard shares the webhook's port. In production put it behind your reverse proxy or VPN so only your network can
reach `/admin`. The sign-in is one account from `.env`, with a signed 8-hour cookie, a header check on every change, and
a limit of 10 sign-in attempts per 15 minutes per address.

## Useful switches

| Setting | Effect |
|---|---|
| `GUARDRAIL_FAIL_MODE=closed` | stop the message when a safety check is down (default: carry on) |
| `CONTENT_INSPECTION_MODE` | off, log or enforce for text read from emails and chats |
| `MCP_GATEWAY_URL` | send Microsoft MCP calls through the LiteLLM proxy |
| `RATE_LIMIT_PER_MINUTE` | messages per employee per minute (default 10) |

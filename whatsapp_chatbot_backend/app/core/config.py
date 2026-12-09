from functools import lru_cache
from urllib.parse import urlsplit
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """All settings, read from environment variables and the .env file."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,  # "KEY=" counts as not set
        extra="ignore",  # ignore .env keys we don't use
    )

    # Application
    app_env: Literal["development", "test", "production"] = "development"
    timezone: str = "Asia/Kolkata"  # India time; used for "today" in the prompt
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # PostgreSQL
    postgres_host: str
    postgres_port: int = 5432
    postgres_user: str
    postgres_password: SecretStr
    postgres_db: str

    # Microsoft sign-in ("{tenant}" in the URLs is replaced by microsoft_tenant_id)
    microsoft_tenant_id: str
    microsoft_client_id: str
    microsoft_client_secret: SecretStr
    microsoft_redirect_uri: str
    microsoft_scopes: str
    microsoft_authorize_url: str = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize"
    microsoft_token_url: str = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
    oauth_state_ttl_minutes: int = 10

    # MCP servers
    microsoft_mcp_url: str | None = None
    powerbi_mcp_url: str | None = None
    # Send Microsoft MCP calls through the LiteLLM proxy's MCP gateway (it then shows them in its metrics). Empty = call
    # the MCP server directly. Example: http://localhost:4000/mcp  (the proxy needs the `mcp_servers` entry).
    mcp_gateway_url: str | None = None
    mcp_gateway_server: str = "microsoft"  # the server's name in litellm/litellm_config.yaml; the gateway prefixes tool names with it
    mcp_allowed_tools: str = ""  # read tools the model may call (comma-separated)
    mcp_confirmed_tools: str = ""  # write tools our code runs only after the employee replies CONFIRM
    mcp_shared_secret: SecretStr | None = None  # signs every MCP call; the MCP server holds the same secret

    # Domo AI
    domo_base_url: str
    domo_api_key: SecretStr
    domo_model: str
    domo_timeout_seconds: float = Field(default=300, gt=0)

    # LiteLLM proxy in front of Claude. Empty URL = Domo only. Domo stays the fallback when the proxy fails.
    litellm_base_url: str | None = None  # e.g. http://localhost:4000/v1
    litellm_api_key: SecretStr | None = None  # the proxy's master key
    litellm_agent_model: str = "sonnet"  # model_name in litellm/litellm_config.yaml: the agent loop
    litellm_light_model: str = "haiku"  # model_name in litellm/litellm_config.yaml: summaries and simple messages
    litellm_timeout_seconds: float = Field(default=120, gt=0)
    llm_max_output_tokens: int = Field(default=2000, gt=0)

    # Decision-model router: a Jev-compatible server (such as laya-serve) that classifies each message.
    # log = only record what it would do; enforce = block injection/abuse, refuse off-scope questions, and send simple messages to the light model.
    # laya-serve: http://localhost:8000  |  hosted Jev through OpenRouter: https://openrouter.ai/api (+ model + key)
    decision_router_url: str | None = None
    decision_router_model: str | None = None  # e.g. typesafe/jev-1.14 for hosted Jev; not needed for laya-serve
    decision_router_path: str = "/v1/systemone"  # AIML API uses /v1/decisions
    decision_router_api_key: SecretStr | None = None
    decision_router_mode: Literal["off", "log", "enforce"] = "log"
    decision_router_timeout_seconds: float = Field(default=3, gt=0)
    decision_router_threshold: float = Field(default=0.85, gt=0, le=1)

    # NVIDIA NemoGuard models behind NeMo Guardrails (each one needs its own running NIM; empty URL = not used).
    nemoguard_content_safety_url: str | None = None  # OpenAI-style base URL, e.g. https://integrate.api.nvidia.com/v1
    # nvidia/llama-3.1-nemotron-safety-guard-8b-v3 (works on the hosted API), nvidia/nemotron-3.5-content-safety, or the older Llama NemoGuard model.
    # The name decides which prompt and parser are used (see PLAIN_MESSAGE_PARSERS in app/agent/guardrails/rails.py).
    nemoguard_content_safety_model: str = "nvidia/llama-3.1-nemoguard-8b-content-safety"
    nemoguard_topic_control_url: str | None = None  # e.g. http://localhost:8011/v1
    nemoguard_jailbreak_url: str | None = None  # base URL of the jailbreak-detect NIM
    nemoguard_jailbreak_endpoint: str = "classify"
    nemoguard_api_key: SecretStr | None = None
    nemoguard_timeout_seconds: float = Field(default=4, gt=0)  # a model rail slower than this is skipped (fails open)
    # What a model rail does with the employee's message: log = record what it would block and let it through, enforce = block.
    nemoguard_mode: Literal["log", "enforce"] = "log"
    # The same for our reply. Kept apart because enforcing it makes every reply wait for the model (about 1 s).
    nemoguard_output_mode: Literal["log", "enforce"] = "log"

    # Text the assistant reads from outside (emails, chats, invites): off | log (only record) | enforce (remove it).
    # Uses fast patterns, plus the decision router's Jev model when it is configured.
    content_inspection_mode: Literal["off", "log", "enforce"] = "enforce"
    # When a safety check (decision router, NemoGuard input rail, content inspection) is enabled but cannot answer
    # (down, slow, error): open = carry on without it, closed = stop the message / drop the tool result.
    guardrail_fail_mode: Literal["open", "closed"] = "open"
    content_inspection_threshold: float = Field(default=0.9, gt=0, le=1)

    tool_cache_seconds: int = Field(default=600, gt=0)  # how long an employee's MCP tool list is cached

    # WhatsApp Cloud API (all optional: without them the webhook answers 503)
    whatsapp_access_token: SecretStr | None = None
    whatsapp_phone_number_id: str | None = None
    whatsapp_verify_token: SecretStr | None = None  # you choose it; Meta sends it back when verifying the URL
    whatsapp_app_secret: SecretStr | None = None  # signs every webhook call (X-Hub-Signature-256)
    whatsapp_api_version: str = "v23.0"
    whatsapp_base_url: str = "https://graph.facebook.com"
    # Emoji reactions (👀 🔍 ✅) are messages for Meta's billing: set false to keep only the typing indicator.
    whatsapp_reactions: bool = True

    # Security
    token_encryption_key: SecretStr
    rate_limit_per_minute: int = Field(default=10, gt=0)
    action_confirmation_minutes: int = Field(default=10, gt=0)  # how long the employee has to confirm a draft
    # False = emails, meeting invitations and so on can only go to people in the employees table.
    allow_external_recipients: bool = False

    mcp_audit_retention_days: int = Field(default=180, gt=0)  # MCP call records are deleted after this (6 months)

    # Admin dashboard at /admin. It stays switched off (404) until ADMIN_PASSWORD is set.
    admin_username: str = "admin"
    admin_password: SecretStr | None = None
    admin_session_hours: int = Field(default=8, gt=0)
    monitor_interval_seconds: int = Field(default=60, ge=10)  # how often each component is probed
    monitor_retention_days: int = Field(default=30, gt=0)  # health probes and request counters are deleted after this
    # Text file (one term per line) of client names, project codenames and so on that are always masked.
    confidential_terms_file: str = "confidential_terms.txt"
    # Last check on the finished prompt before it leaves for the model: off, log (only report), or enforce.
    egress_check: Literal["off", "log", "enforce"] = "enforce"

    # Neon Postgres is the database when this is set (postgresql://user:password@host/db?sslmode=require). Empty = use
    # the local POSTGRES_* values above. Tables live in the role's schema (search_path), here "chatbot".
    neon_database_url: SecretStr | None = None

    # Daily morning briefing over WhatsApp: today's meetings and unread Teams chats. Off until you turn it on.
    briefing_enabled: bool = False
    briefing_time: str = Field(default="08:30", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")  # local time (TIMEZONE), HH:MM
    briefing_window_hours: int = Field(default=3, gt=0)  # a late start still sends, but not after this many hours
    briefing_weekdays_only: bool = True
    # WhatsApp only lets a business send free text to someone who wrote in the last 24 hours. For a briefing that
    # arrives first thing, create an approved template (2 variables: {{1}} first name, {{2}} the summary) and name it here.
    briefing_template_name: str | None = None
    briefing_template_language: str = "en"

    # Agent tuning (token counts are estimates: characters / 4)
    agent_recent_messages: int = Field(default=10, gt=0)
    agent_compaction_trigger_tokens: int = Field(default=4000, gt=0)
    agent_summary_max_tokens: int = Field(default=500, gt=0)
    agent_max_context_tokens: int = Field(default=12000, gt=0)
    agent_history_messages: int = Field(default=30, gt=0)  # newest messages sent to the model; each one costs ~30 ms to mask
    agent_tool_result_max_tokens: int = Field(default=3000, gt=0)
    agent_max_tool_calls: int = Field(default=5, gt=0)
    agent_request_timeout_seconds: float = Field(default=600, gt=0)

    @property
    def database_url(self) -> URL:
        """Where the app stores everything: Neon when NEON_DATABASE_URL is set, else the local PostgreSQL."""
        if self.neon_database_url:
            parts = urlsplit(self.neon_database_url.get_secret_value())
            return URL.create(
                drivername="postgresql+asyncpg",
                username=parts.username,
                password=parts.password,
                host=parts.hostname,
                port=parts.port or 5432,
                database=parts.path.lstrip("/"),
            )
        return self.local_database_url

    @property
    def local_database_url(self) -> URL:
        """Async SQLAlchemy URL built from the separate POSTGRES_* values (the old local database)."""
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )

    @property
    def microsoft_authorize_endpoint(self) -> str:
        return self.microsoft_authorize_url.format(tenant=self.microsoft_tenant_id)

    @property
    def microsoft_token_endpoint(self) -> str:
        return self.microsoft_token_url.format(tenant=self.microsoft_tenant_id)

    @property
    def mcp_allowed_tool_names(self) -> set[str]:
        return {name.strip() for name in self.mcp_allowed_tools.split(",") if name.strip()}

    @property
    def mcp_confirmed_tool_names(self) -> set[str]:
        return {name.strip() for name in self.mcp_confirmed_tools.split(",") if name.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

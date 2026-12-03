from functools import lru_cache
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
    mcp_allowed_tools: str = ""  # read tools the model may call (comma-separated)
    mcp_confirmed_tools: str = ""  # write tools our code runs only after the employee replies CONFIRM

    # Domo AI
    domo_base_url: str
    domo_api_key: SecretStr
    domo_model: str
    domo_timeout_seconds: float = Field(default=300, gt=0)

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

    # Agent tuning (token counts are estimates: characters / 4)
    agent_recent_messages: int = Field(default=10, gt=0)
    agent_compaction_trigger_tokens: int = Field(default=4000, gt=0)
    agent_summary_max_tokens: int = Field(default=500, gt=0)
    agent_max_context_tokens: int = Field(default=12000, gt=0)
    agent_tool_result_max_tokens: int = Field(default=3000, gt=0)
    agent_max_tool_calls: int = Field(default=5, gt=0)
    agent_request_timeout_seconds: float = Field(default=600, gt=0)

    @property
    def database_url(self) -> URL:
        """Async SQLAlchemy URL built from the separate POSTGRES_* values."""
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

"""Refuse to start with a configuration that would weaken the security design."""

from app.core.config import Settings, settings

WRITE_PREFIXES = ("send_", "create_", "delete_", "update_", "cancel_", "reply", "forward", "move_", "post_")


def problems(s: Settings) -> list[str]:
    found = []
    for scope in s.microsoft_scopes.split():
        if scope.lower().endswith(".all"):  # tenant-wide: reaches other people's data, not just the employee's
            found.append(f"MICROSOFT_SCOPES has the tenant-wide scope {scope}; use per-user scopes only")
    both = s.mcp_allowed_tool_names & s.mcp_confirmed_tool_names
    if both:
        found.append(f"Tools in both MCP_ALLOWED_TOOLS and MCP_CONFIRMED_TOOLS (would skip the confirmation): {sorted(both)}")
    writes = sorted(n for n in s.mcp_allowed_tool_names if n.startswith(WRITE_PREFIXES))
    if writes:
        found.append(f"MCP_ALLOWED_TOOLS has write-looking tools the model could call without a confirmation: {writes}")

    if s.app_env == "production":
        if s.microsoft_tenant_id.lower() in {"consumers", "common", "organizations"}:
            found.append("MICROSOFT_TENANT_ID must be your own tenant id in production")
        if not s.microsoft_redirect_uri.startswith("https://"):
            found.append("MICROSOFT_REDIRECT_URI must be https in production")
        if s.log_level == "DEBUG":
            found.append("LOG_LEVEL=DEBUG is not allowed in production")
        if (s.microsoft_mcp_url or s.powerbi_mcp_url) and s.mcp_shared_secret is None:
            found.append("MCP_SHARED_SECRET is required in production (the MCP server must only accept our backend)")
        if s.admin_password is not None and len(s.admin_password.get_secret_value()) < 12:
            found.append("ADMIN_PASSWORD must be at least 12 characters in production")
        if s.egress_check != "enforce":
            found.append("EGRESS_CHECK must be 'enforce' in production")
    return found


def assert_safe_config(s: Settings = settings) -> None:
    if found := problems(s):
        raise RuntimeError("Unsafe configuration, not starting:\n- " + "\n- ".join(found))

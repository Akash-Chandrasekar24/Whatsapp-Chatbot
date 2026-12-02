import re

from fastmcp.exceptions import ToolError

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def clean_emails(values: list[str] | None, name: str, max_count: int) -> list[str]:
    """Trim, drop blanks and duplicates, and check every address."""
    cleaned = list(dict.fromkeys(v.strip() for v in values or [] if v and v.strip()))
    if len(cleaned) > max_count or not all(EMAIL.match(v) for v in cleaned):
        raise ToolError(f"{name} must be at most {max_count} valid email addresses.")
    return cleaned


def require_text(value: str, name: str, max_chars: int) -> str:
    """Trim, and check the text is not empty or too long."""
    value = value.strip()
    if not value:
        raise ToolError(f"{name} must not be empty.")
    if len(value) > max_chars:
        raise ToolError(f"{name} must be at most {max_chars} characters.")
    return value

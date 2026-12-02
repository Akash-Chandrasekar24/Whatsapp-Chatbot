CHARS_PER_TOKEN = 4  # rough estimate; slightly over-counts, which is the safe side


def estimate_tokens(text: str) -> int:
    return -(-len(text) // CHARS_PER_TOKEN)  # ceiling division


def truncate_to_tokens(text: str, max_tokens: int) -> str:
    """Cut text to roughly `max_tokens`, marking that it was shortened."""
    max_chars = max_tokens * CHARS_PER_TOKEN
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n...[truncated]"

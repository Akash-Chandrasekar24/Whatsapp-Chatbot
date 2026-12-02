import html
import re


def html_to_text(value: str) -> str:
    """Plain text from the HTML that Teams returns."""
    value = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", value)
    value = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", value)
    value = re.sub(r"<[^>]+>", " ", value)
    value = html.unescape(value)
    value = re.sub(r"[ \t\xa0]+", " ", value)
    value = re.sub(r"\s*\n\s*", "\n", value)
    return value.strip()

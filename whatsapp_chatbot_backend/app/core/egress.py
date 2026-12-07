"""Last check on the finished prompt, just before it leaves for the model.

The PII vault should already have masked everything. This catches what it missed (a new code path, an
unexpected field): secrets and card numbers stop the call, other personal data is replaced. Only the kinds
and counts are logged, never the values.
"""

import logging
import re
from collections import Counter

from app.core.config import settings
from app.core.exceptions import DomoError
from app.core.pii import (
    IN_AADHAAR_REGEX,
    IN_MOBILE_REGEX,
    IN_PAN_REGEX,
    SECRET_CONTEXT_REGEXES,
    SECRET_TOKEN_REGEXES,
)

logger = logging.getLogger(__name__)


class EgressBlocked(DomoError):
    """The prompt still holds a secret or card number. The message names the kinds, never the values."""


_FLAGS = re.IGNORECASE


def _is_card(match: re.Match[str]) -> bool:
    digits = [int(c) for c in re.sub(r"\D", "", match.group())]
    if digits[0] not in (3, 4, 5, 6):  # card networks; stops long ids and timestamps from matching
        return False
    total = sum(d if i % 2 == 0 else (d * 2 - 9 if d > 4 else d * 2) for i, d in enumerate(reversed(digits)))
    return total % 10 == 0  # Luhn check


# (kind, pattern, blocks the call?, extra check on a match). Order matters: secrets and cards go first,
# so a token or card number is not also read as a phone number.
_RULES = [
    ("SECRET_TOKEN", re.compile("|".join(SECRET_TOKEN_REGEXES), _FLAGS), True, None),
    ("SECRET", re.compile("|".join(SECRET_CONTEXT_REGEXES), _FLAGS), False, None),
    ("CARD", re.compile(r"(?<!\d)(?:\d{4}[ -]?){3}\d{3,4}(?!\d)"), True, _is_card),
    ("EMAIL", re.compile(r"\b[\w.%+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b"), False, None),
    ("PHONE", re.compile(IN_MOBILE_REGEX), False, None),
    ("AADHAAR", re.compile(IN_AADHAAR_REGEX), False, None),
    ("PAN", re.compile(IN_PAN_REGEX), False, None),
]


def enforce(prompt: str) -> str:
    """Return the prompt that may be sent. Raises EgressBlocked for secrets and card numbers."""
    mode = settings.egress_check
    if mode == "off":
        return prompt

    found: Counter[str] = Counter()
    blocking: set[str] = set()
    cleaned = prompt
    for kind, pattern, blocks, is_real in _RULES:

        def swap(match: re.Match[str]) -> str:
            if is_real and not is_real(match):
                return match.group()
            found[kind] += 1
            return f"[REDACTED_{kind}]"

        cleaned = pattern.sub(swap, cleaned)
        if blocks and found[kind]:
            blocking.add(kind)

    if not found:
        return prompt
    logger.warning("Egress check found unmasked data in the prompt: %s (mode=%s)", dict(found), mode)
    if mode == "log":
        return prompt
    if blocking:
        raise EgressBlocked(f"Prompt blocked: it still contains {', '.join(sorted(blocking))}")
    return cleaned

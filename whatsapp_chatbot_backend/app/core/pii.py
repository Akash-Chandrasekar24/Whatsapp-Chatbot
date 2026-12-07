import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer

from app.core.config import PROJECT_ROOT, settings

ENTITIES = [
    "PERSON",
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "IN_MOBILE",
    "CREDIT_CARD",
    "IBAN_CODE",
    "IP_ADDRESS",
    "IN_PAN",
    "IN_AADHAAR",
    "IN_GSTIN",
    "IN_BANK_ACCOUNT",
    "SECRET",
    "CONFIDENTIAL",
]

# Short names used inside placeholders, e.g. <EMAIL_1>.
LABELS = {
    "EMAIL_ADDRESS": "EMAIL",
    "PHONE_NUMBER": "PHONE",
    "IN_MOBILE": "PHONE",
    "CREDIT_CARD": "CARD",
    "IBAN_CODE": "IBAN",
    "IP_ADDRESS": "IP",
    "IN_PAN": "PAN",
    "IN_AADHAAR": "AADHAAR",
    "IN_GSTIN": "GSTIN",
    "IN_BANK_ACCOUNT": "BANK",
    "SECRET": "SECRET",
    "CONFIDENTIAL": "CONFIDENTIAL",
    "PERSON": "PERSON",
}

MIN_SCORE = 0.4
PLACEHOLDER_PATTERN = re.compile(r"<[A-Z]+_\d+>")

# Shared with the egress check (app/core/egress.py), which scans the final prompt with the same patterns.
IN_MOBILE_REGEX = r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)"
IN_PAN_REGEX = r"\b[A-Z]{5}[0-9]{4}[A-Z]\b"
IN_AADHAAR_REGEX = r"\b[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}\b"
IN_GSTIN_REGEX = r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b"
IN_BANK_ACCOUNT_REGEX = r"\b(?:a/c|acct?|account)(?:\s*(?:no\.?|number|#))?\s*[:\-]?\s*\d{9,18}\b"
# Keys and tokens with a fixed shape: sure enough to block a prompt that still contains one.
SECRET_TOKEN_REGEXES = [
    r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}",  # API keys
    r"\bAKIA[0-9A-Z]{16}\b",  # AWS access key
    r"\bgh[pousr]_[A-Za-z0-9]{30,}",  # GitHub token
    r"\bEAA[A-Za-z0-9]{20,}",  # Meta / WhatsApp access token
    r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]+",  # JWT
    r"\bbearer\s+[A-Za-z0-9\-._~+/]{20,}=*",
]
# Passwords and one-time codes found by the words around them: can be wrong, so they are only masked.
SECRET_CONTEXT_REGEXES = [
    r"\b(?:password|passwd|pwd)\b\s*(?:is|=|:|-)\s*[\"']?\S{4,}",
    r"\b(?:otp|passcode|verification code|one[- ]time (?:password|code))\b\D{0,12}\d{4,8}\b",
]

_INDIA_RECOGNIZERS = [
    PatternRecognizer(supported_entity="IN_MOBILE", patterns=[Pattern("in_mobile", IN_MOBILE_REGEX, 0.6)]),
    PatternRecognizer(supported_entity="IN_PAN", patterns=[Pattern("in_pan", IN_PAN_REGEX, 0.7)]),
    PatternRecognizer(supported_entity="IN_AADHAAR", patterns=[Pattern("in_aadhaar", IN_AADHAAR_REGEX, 0.6)]),
    PatternRecognizer(supported_entity="IN_GSTIN", patterns=[Pattern("in_gstin", IN_GSTIN_REGEX, 0.8)]),
    PatternRecognizer(
        supported_entity="IN_BANK_ACCOUNT", patterns=[Pattern("in_bank_account", IN_BANK_ACCOUNT_REGEX, 0.8)]
    ),
    PatternRecognizer(
        supported_entity="SECRET",
        patterns=[Pattern(f"secret_{i}", r, 0.95) for i, r in enumerate(SECRET_TOKEN_REGEXES + SECRET_CONTEXT_REGEXES)],
    ),
]


def load_confidential_terms(path: Path | None = None) -> list[str]:
    """Client names, project codenames and so on, one per line (# starts a comment). Missing file = none."""
    path = path or PROJECT_ROOT / settings.confidential_terms_file
    if not path.is_file():
        return []
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


_MARKDOWN = re.compile(r"[*`~]")
_EDGE_NOISE = " \t\n\"'"  # never part of any PII value
_PERSON_EDGE_NOISE = _EDGE_NOISE + ".,:;!?()[]{}<>-*_"  # nor of a name


def _trim(text: str, start: int, end: int, entity: str) -> tuple[int, int]:
    """Shrink a span so it does not start or end with punctuation."""
    noise = _PERSON_EDGE_NOISE if entity == "PERSON" else _EDGE_NOISE
    while start < end and text[start] in noise:
        start += 1
    while end > start and text[end - 1] in noise:
        end -= 1
    return start, end


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    entity: str
    score: float


class PiiDetector:
    """Finds personal data in text with Microsoft Presidio. Load once (takes ~10 seconds)."""

    def __init__(self, terms_file: Path | None = None) -> None:
        self._analyzer = AnalyzerEngine()
        for recognizer in _INDIA_RECOGNIZERS:
            self._analyzer.registry.add_recognizer(recognizer)
        if terms := load_confidential_terms(terms_file):  # always masked, whatever the context
            self._analyzer.registry.add_recognizer(
                PatternRecognizer(supported_entity="CONFIDENTIAL", deny_list=terms, deny_list_score=1.0)
            )

    def find(self, text: str) -> list[Span]:
        """Non-overlapping PII spans. On overlap the higher score (then longer span) wins."""
        # Markdown marks (our own replies use **bold**) would end up inside names ("Ravi Kumar*" is not
        # "Ravi Kumar"), so blank them out for detection. Same length: the positions still match `text`.
        results = self._analyzer.analyze(
            text=_MARKDOWN.sub(" ", text), language="en", entities=ENTITIES, score_threshold=MIN_SCORE
        )
        ranked = sorted(results, key=lambda r: (-r.score, -(r.end - r.start)))
        chosen: list[Span] = []
        for r in ranked:
            if all(r.end <= s.start or r.start >= s.end for s in chosen):
                start, end = _trim(text, r.start, r.end, r.entity_type)
                if start < end:
                    chosen.append(Span(start, end, r.entity_type, r.score))
        return sorted(chosen, key=lambda s: s.start)


class PiiVault:
    """Per-request lookup table: real value <-> placeholder.

    mask() swaps personal data for placeholders before text goes to the model;
    restore() swaps them back in what the model returns. The same value always
    gets the same placeholder. The vault lives for one request only.
    """

    def __init__(self, detector: PiiDetector) -> None:
        self._detector = detector
        self._placeholder_by_value: dict[tuple[str, str], str] = {}
        self._value_by_placeholder: dict[str, str] = {}
        self._counters: dict[str, int] = {}

    async def mask(self, text: str) -> str:
        if not text:
            return text
        spans = await asyncio.to_thread(self._detector.find, text)  # CPU-bound, keep off the event loop
        parts: list[str] = []
        position = 0
        for span in spans:
            parts.append(text[position : span.start])
            parts.append(self._placeholder(span.entity, text[span.start : span.end]))
            position = span.end
        parts.append(text[position:])
        return "".join(parts)

    async def mask_value(self, value: Any) -> Any:
        """mask() for nested data: each text value is masked on its own (names are found far more reliably
        in a short string than inside a long JSON text). Dict keys are left as they are."""
        if isinstance(value, str):
            # Text with letters, or a long number (a phone or ID number alone in a field, maybe with spaces).
            needs_check = re.search(r"[A-Za-z]", value) or sum(c.isdigit() for c in value) >= 6
            return await self.mask(value) if len(value) >= 3 and needs_check else value
        if isinstance(value, dict):
            return {k: await self.mask_value(v) for k, v in value.items()}
        if isinstance(value, list):
            return [await self.mask_value(v) for v in value]
        return value

    def restore(self, text: str) -> str:
        """Put real values back. Unknown placeholders are left as they are."""
        return PLACEHOLDER_PATTERN.sub(lambda m: self._value_by_placeholder.get(m.group(), m.group()), text)

    def restore_value(self, value: Any) -> Any:
        """restore() for nested data such as tool arguments (dicts, lists, strings)."""
        if isinstance(value, str):
            return self.restore(value)
        if isinstance(value, dict):
            return {k: self.restore_value(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.restore_value(v) for v in value]
        return value

    def _placeholder(self, entity: str, value: str) -> str:
        label = LABELS.get(entity, entity)
        key = (label, value)
        if key not in self._placeholder_by_value:
            self._counters[label] = self._counters.get(label, 0) + 1
            placeholder = f"<{label}_{self._counters[label]}>"
            self._placeholder_by_value[key] = placeholder
            self._value_by_placeholder[placeholder] = value
        return self._placeholder_by_value[key]

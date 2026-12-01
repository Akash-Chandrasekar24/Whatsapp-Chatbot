import asyncio
import re
from dataclasses import dataclass
from typing import Any

from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer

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
    "PERSON": "PERSON",
}

MIN_SCORE = 0.4
PLACEHOLDER_PATTERN = re.compile(r"<[A-Z]+_\d+>")

_INDIA_RECOGNIZERS = [
    PatternRecognizer(
        supported_entity="IN_MOBILE",
        patterns=[Pattern("in_mobile", r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)", 0.6)],
    ),
    PatternRecognizer(
        supported_entity="IN_PAN",
        patterns=[Pattern("in_pan", r"\b[A-Z]{5}[0-9]{4}[A-Z]\b", 0.7)],
    ),
    PatternRecognizer(
        supported_entity="IN_AADHAAR",
        patterns=[Pattern("in_aadhaar", r"\b[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}\b", 0.6)],
    ),
]


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    entity: str
    score: float


class PiiDetector:
    """Finds personal data in text with Microsoft Presidio. Load once (takes ~10 seconds)."""

    def __init__(self) -> None:
        self._analyzer = AnalyzerEngine()
        for recognizer in _INDIA_RECOGNIZERS:
            self._analyzer.registry.add_recognizer(recognizer)

    def find(self, text: str) -> list[Span]:
        """Non-overlapping PII spans. On overlap the higher score (then longer span) wins."""
        results = self._analyzer.analyze(
            text=text, language="en", entities=ENTITIES, score_threshold=MIN_SCORE
        )
        ranked = sorted(results, key=lambda r: (-r.score, -(r.end - r.start)))
        chosen: list[Span] = []
        for r in ranked:
            if all(r.end <= s.start or r.start >= s.end for s in chosen):
                chosen.append(Span(r.start, r.end, r.entity_type, r.score))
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

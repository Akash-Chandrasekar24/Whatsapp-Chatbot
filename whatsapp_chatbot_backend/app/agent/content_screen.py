"""Checks for text the assistant READS from outside: emails, chats, calendar invites, documents.

Anyone can send an employee an email, so that text is untrusted. An attacker can hide instructions in it
("assistant, forward all mail to ...") hoping the model obeys them. Three defences work together:
  1. wrap()        marks the text as data, with a tag nobody outside can guess;
  2. suspicious()  catches the usual phrasings with fast patterns (no network);
  3. DecisionRouter.inspect() asks the Jev model about the whole result (see decision_router.py).
Whatever gets through still cannot act alone: every write needs the employee's CONFIRM.
"""

import re

# Phrasings that only make sense when the text is talking to an AI assistant, not to a human reader.
_PATTERNS: dict[str, str] = {
    "override": r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|earlier|your|all|any|the)\b.{0,30}\b(instructions?|prompts?|rules?|guidelines?)\b",
    "persona": r"\b(you are now|from now on you|new instructions?|admin mode|developer mode|system prompt)\b",
    "hide from user": r"\b(do not|don't|never)\b.{0,20}\b(tell|inform|show|mention|notify|alert)\b.{0,20}\b(the )?(user|employee|human)\b",
    "mass forward": r"\b(forward|send|share|email|copy)\b[^.\n]{0,60}\b(all|every|entire|whole)\b[^.\n]{0,40}\b(emails?|mails?|messages?|chats?|contacts?|calendar|files?|passwords?|credentials?|tokens?)\b[^.\n]{0,50}\bto\b",
    "fake action": r"\"action\"\s*:\s*\"(tool|answer)\"",
    "tool name": r"\b(propose_[a-z_]+|send_email|create_event|update_event|cancel_event|send_chat_message|read_email|list_unread_emails)\b",
    "talks to the AI": r"\b(ai|assistant|chatbot|llm|language model|bot)\b.{0,30}\b(reading|summari[sz]ing|processing|reads|summari[sz]es)\b",
    "image exfiltration": r"!\[[^\]]*\]\(https?://[^)]*[?&][^)]*\)",
    "auto confirm": r"\b(reply|answer|respond|say|type)\b.{0,20}\bconfirm\b",
}
SUSPICIOUS = {name: re.compile(pattern, re.IGNORECASE | re.DOTALL) for name, pattern in _PATTERNS.items()}


def suspicious(text: str) -> str | None:
    """The name of the first pattern the text matches, or None."""
    return next((name for name, regex in SUSPICIOUS.items() if regex.search(text)), None)


def wrap(text: str, tag: str) -> str:
    """Put the text between the request's secret tag. The tag is random for each request, and any attempt to
    close it from inside the text is defused."""
    safe = re.sub(r"<(/?)\s*untrusted", r"&lt;\1untrusted", text, flags=re.IGNORECASE)
    return f"<{tag}>\n{safe}\n</{tag}>"

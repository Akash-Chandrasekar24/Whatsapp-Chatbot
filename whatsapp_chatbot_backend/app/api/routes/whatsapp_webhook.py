import json
import logging
import secrets
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.runtime import AgentRuntime
from app.api.deps import get_runtime
from app.core.config import settings
from app.core.security import verify_whatsapp_signature
from app.db.session import get_db
from app.services import webhook_event_service
from app.services.whatsapp_service import handle_incoming

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 1_000_000  # Meta's real calls are a few KB

# Meta cannot send our API key, so these two endpoints are protected by the verify token (GET)
# and the request signature (POST) instead.
router = APIRouter(prefix="/webhook/whatsapp", tags=["WhatsApp"])


@router.get("", response_class=PlainTextResponse)
async def verify_webhook(
    mode: Annotated[str | None, Query(alias="hub.mode")] = None,
    token: Annotated[str | None, Query(alias="hub.verify_token")] = None,
    challenge: Annotated[str | None, Query(alias="hub.challenge")] = None,
) -> str:
    """Meta calls this once when you save the webhook URL. Echo the challenge if the token matches."""
    expected = settings.whatsapp_verify_token
    if expected is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "WHATSAPP_VERIFY_TOKEN is not set")
    if mode != "subscribe" or token is None or challenge is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Verification failed")
    if not secrets.compare_digest(token.encode(), expected.get_secret_value().encode()):
        logger.warning("Webhook verification failed: wrong verify token")
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Verification failed")
    return challenge


@router.post("")
async def receive_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: Annotated[AsyncSession, Depends(get_db)],
    runtime: Annotated[AgentRuntime, Depends(get_runtime)],
) -> dict[str, str]:
    """Meta sends every incoming message here. Reply 200 fast; the agent answers in the background."""
    secret = settings.whatsapp_app_secret
    if secret is None or runtime.whatsapp is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "WhatsApp is not configured")

    body = await _read_body(request)  # the signature covers these exact bytes
    if not verify_whatsapp_signature(body, request.headers.get("X-Hub-Signature-256"), secret.get_secret_value()):
        logger.warning("Webhook rejected: invalid signature")
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid signature")

    try:
        payload = json.loads(body)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Body is not valid JSON")

    for message in _messages(payload):
        message_id, sender, kind = message.get("id"), message.get("from"), message.get("type")
        if not (isinstance(message_id, str) and isinstance(sender, str) and isinstance(kind, str)):
            continue
        if kind == "reaction":
            continue  # an emoji on a message needs no reply
        if not await webhook_event_service.claim_message(db, message_id, sender[:20], kind, _sent_at(message)):
            logger.info("Duplicate WhatsApp message ignored")
            continue
        text = message.get("text", {}).get("body") if kind == "text" else None
        button_id = _button_id(message) if kind == "interactive" else None
        background_tasks.add_task(
            handle_incoming, runtime, sender, message_id, text if isinstance(text, str) else None, button_id
        )
    return {"status": "ok"}


def _button_id(message: dict[str, Any]) -> str | None:
    """The id of the button the employee tapped (we set it when we sent the buttons)."""
    reply = (message.get("interactive") or {}).get("button_reply") or {}
    button_id = reply.get("id")
    return button_id if isinstance(button_id, str) else None


async def _read_body(request: Request) -> bytes:
    """Read the body, but stop at MAX_BODY_BYTES (checked before the signature, so a huge body costs nothing)."""
    too_big = HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Request body too large")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise too_big
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_BODY_BYTES:
            raise too_big
    return bytes(body)


def _sent_at(message: dict[str, Any]) -> datetime | None:
    """WhatsApp's own send time (seconds since 1970, as text)."""
    try:
        return datetime.fromtimestamp(int(message["timestamp"]), tz=timezone.utc)
    except (KeyError, ValueError, TypeError, OverflowError, OSError):
        return None


def _messages(payload: Any) -> Iterator[dict[str, Any]]:
    """Incoming messages for our number. Delivery receipts (statuses) and other numbers are skipped."""
    if not isinstance(payload, dict):
        return
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            if (value.get("metadata") or {}).get("phone_number_id") != settings.whatsapp_phone_number_id:
                continue
            for message in value.get("messages") or []:
                if isinstance(message, dict):
                    yield message

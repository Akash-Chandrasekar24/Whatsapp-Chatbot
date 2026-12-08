import re
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import McpError, McpToolError, MicrosoftAuthError
from app.integrations import mcp_client
from app.models import PendingAction
from app.services import employee_service, event_service, oauth_service
from app.services.action_types import BY_KEY, ActionType

CONFIRM_WORDS = {"confirm", "confirmed", "yes", "y"}
CANCEL_WORDS = {"cancel", "no", "n", "discard"}

EXPIRED_MESSAGE = "That request expired, so nothing was done. Please ask again."
CANCELLED_MESSAGE = "Cancelled. Nothing was done."
ALREADY_HANDLED_MESSAGE = "That request was already handled."


class ActionInvalid(Exception):
    """The model's draft could not be saved. The message goes back to the model, so it can fix or ask."""


def classify_reply(text: str) -> str | None:
    """'confirm' or 'cancel' only for an exact short reply. Anything else goes to the agent as usual."""
    word = re.sub(r"[^a-z ]", "", text.lower()).strip()
    if word in CONFIRM_WORDS:
        return "confirm"
    if word in CANCEL_WORDS:
        return "cancel"
    return None


async def has_pending(db: AsyncSession, employee_id: int) -> bool:
    """True while this employee has a draft waiting for CONFIRM / CANCEL (so "make it shorter" is about that draft)."""
    found = await db.scalar(
        select(PendingAction.id)
        .where(
            PendingAction.employee_id == employee_id,
            PendingAction.status == "pending",
            PendingAction.expires_at > func.now(),
        )
        .limit(1)
    )
    return found is not None


async def propose(
    db: AsyncSession, employee_id: int, spec: ActionType, arguments: dict[str, Any]
) -> tuple[str, int]:
    """Check the model's details and save them as a draft (replacing an earlier unconfirmed one).

    Returns the preview text and the draft's id (the Confirm / Cancel buttons carry that id).
    """
    try:
        draft = spec.draft.model_validate(arguments)
    except ValidationError as exc:
        problem = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())[:300]
        raise ActionInvalid(f"The details are not valid ({problem}). Ask the employee to correct them.") from exc

    extra: dict[str, Any] = await _check_recipients(db, draft)
    if spec.enrich:
        extra.update(await _look_up(db, employee_id, spec, draft))

    await _close_pending(db, employee_id, "cancelled")
    row = PendingAction(
        employee_id=employee_id,
        action_type=spec.key,
        payload={**draft.model_dump(mode="json"), **extra},
        expires_at=datetime.now(UTC) + timedelta(minutes=settings.action_confirmation_minutes),
    )
    db.add(row)
    await db.commit()
    action_id = row.id  # expire_on_commit is off, so the id is still loaded
    await event_service.log_event(db, "action_proposed", employee_id=employee_id, details={"action": spec.key})
    return spec.preview(draft, extra), action_id


async def _check_recipients(db: AsyncSession, draft: Any) -> dict[str, Any]:
    """Match the draft's email addresses to the company directory.

    Returns {"names": {email: "First Last"}} for the preview. Unless ALLOW_EXTERNAL_RECIPIENTS is on, an address
    that is not an active employee is refused: messages and invitations can only go to colleagues.
    """
    addresses = [a for field in ("to", "cc", "attendees", "add_attendees") for a in getattr(draft, field, None) or []]
    if not addresses:
        return {}
    names = await employee_service.names_by_email(db, addresses)
    outside = [a for a in addresses if a not in names]
    if outside and not settings.allow_external_recipients:
        raise ActionInvalid(
            f"{', '.join(outside)} is not in the company directory, and messages can only go to colleagues. "
            "Tell the employee, and ask for the colleague's name instead of an email address."
        )
    return {"names": names}


async def _look_up(db: AsyncSession, employee_id: int, spec: ActionType, draft: Any) -> dict[str, Any]:
    """Run the action's lookup (e.g. who is in a Teams chat) so the preview shows verified details."""
    try:
        token = await oauth_service.get_valid_access_token(db, employee_id)
        if token is None:
            raise ActionInvalid("Microsoft 365 is not connected, so this cannot be prepared.")
        return await spec.enrich(draft, token)
    except MicrosoftAuthError as exc:
        raise ActionInvalid("Microsoft is temporarily unavailable. Ask the employee to try again later.") from exc
    except McpError as exc:
        raise ActionInvalid(f"Could not check the details with Microsoft ({exc}).") from exc


async def resolve(db: AsyncSession, employee_id: int, decision: str, action_id: int | None = None) -> str | None:
    """Apply 'confirm' or 'cancel' to a waiting draft of this employee.

    A typed reply (no action_id) applies to the newest waiting draft; None if there is none, and the message
    goes to the agent as usual. A button tap carries the draft's id and always gets an answer: an old
    button can never act on a different, newer draft.
    """
    if action_id is not None:
        row = await db.scalar(
            select(PendingAction).where(PendingAction.id == action_id, PendingAction.employee_id == employee_id)
        )
        if row is None or row.status != "pending":
            return EXPIRED_MESSAGE if row is not None and row.status == "expired" else ALREADY_HANDLED_MESSAGE
    else:
        row = await db.scalar(
            select(PendingAction)
            .where(PendingAction.employee_id == employee_id, PendingAction.status == "pending")
            .order_by(PendingAction.id.desc())
            .limit(1)
        )
        if row is None:
            return None
    action_id, action_type, payload, expires_at = row.id, row.action_type, row.payload, row.expires_at  # plain values

    if expires_at <= datetime.now(UTC):
        await _set_status(db, action_id, "expired")
        await event_service.log_event(db, "action_expired", "failure", employee_id)
        return EXPIRED_MESSAGE
    if decision == "cancel":
        await _set_status(db, action_id, "cancelled")
        await event_service.log_event(db, "action_cancelled", employee_id=employee_id)
        return CANCELLED_MESSAGE

    # Confirm: claim the draft in one atomic step, so two quick replies can never run it twice.
    claimed = await db.execute(
        update(PendingAction)
        .where(PendingAction.id == action_id, PendingAction.status == "pending", PendingAction.expires_at > func.now())
        .values(status="executing")
        .returning(PendingAction.id)
    )
    won = claimed.first() is not None
    await db.commit()
    if not won:
        return ALREADY_HANDLED_MESSAGE
    return await _execute(db, employee_id, action_id, action_type, payload)


async def _execute(db: AsyncSession, employee_id: int, action_id: int, action_type: str, payload: dict[str, Any]) -> str:
    """Run the action from the SAVED details, as this employee."""
    spec = BY_KEY.get(action_type)
    if spec is None or spec.mcp_tool not in settings.mcp_confirmed_tool_names:
        return await _fail(db, employee_id, action_id, spec, "this action is turned off", certain=True)

    try:
        token = await oauth_service.get_valid_access_token(db, employee_id)
    except MicrosoftAuthError:
        return await _fail(db, employee_id, action_id, spec, "Microsoft is temporarily unavailable", certain=True)
    if token is None:
        return await _fail(db, employee_id, action_id, spec, "Microsoft is not connected", certain=True)

    try:
        await mcp_client.call_tool(
            settings.microsoft_mcp_url, token, spec.mcp_tool, spec.mcp_arguments(payload), action_id=action_id
        )
    except McpToolError as exc:  # the tool answered with an error: it definitely did not happen
        return await _fail(db, employee_id, action_id, spec, str(exc), certain=True)
    except McpError as exc:  # no answer (e.g. timeout): it may or may not have happened
        return await _fail(db, employee_id, action_id, spec, str(exc), certain=False)

    await _set_status(db, action_id, "done")
    await event_service.log_event(db, "action_executed", employee_id=employee_id, details={"action": spec.key})
    return spec.done(payload)


async def _fail(
    db: AsyncSession, employee_id: int, action_id: int, spec: ActionType | None, reason: str, *, certain: bool
) -> str:
    await _set_status(db, action_id, "failed")
    await event_service.log_event(
        db, "action_failed", "failure", employee_id, {"action": spec.key if spec else None, "reason": reason[:200]}
    )
    what = spec.failed if spec else "do that"
    message = f"Sorry, I couldn't {what}: {reason.rstrip('.')}."
    if certain:
        return message + " Nothing was done."
    return message + " I'm not sure whether it went through, so please check before trying again."


async def _set_status(db: AsyncSession, action_id: int, status: str) -> None:
    await db.execute(
        update(PendingAction).where(PendingAction.id == action_id).values(status=status, resolved_at=func.now())
    )
    await db.commit()


async def _close_pending(db: AsyncSession, employee_id: int, status: str) -> None:
    await db.execute(
        update(PendingAction)
        .where(PendingAction.employee_id == employee_id, PendingAction.status == "pending")
        .values(status=status, resolved_at=func.now())
    )
    await db.commit()

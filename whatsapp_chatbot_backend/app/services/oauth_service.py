import logging
from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import MicrosoftAuthError
from app.core.security import (
    code_challenge_s256,
    decrypt_token,
    encrypt_token,
    generate_code_verifier,
    generate_state,
)
from app.integrations import microsoft_oauth_client
from app.models import Employee, OAuthState, OAuthToken
from app.schemas.microsoft import MicrosoftTokenResponse
from app.services import event_service

logger = logging.getLogger(__name__)

PROVIDER = "microsoft"
PERSONAL_ACCOUNTS_TENANT_ID = "9188040d-6c67-4c5b-b112-36a304b66dad"  # Microsoft's tenant for Outlook.com accounts
REFRESH_MARGIN = timedelta(minutes=5)  # refresh when the token expires within this time
INVALID_LINK_MESSAGE = "This sign-in link is invalid, expired or already used. Ask the assistant for a new one."


async def is_connected(db: AsyncSession, employee_id: int) -> bool:
    token_id = await db.scalar(
        select(OAuthToken.id).where(OAuthToken.employee_id == employee_id, OAuthToken.provider == PROVIDER)
    )
    return token_id is not None


async def create_connect_url(db: AsyncSession, employee_id: int, email: str) -> str:
    """Start a sign-in: save state + PKCE verifier, return the Microsoft login URL."""
    state = generate_state()
    code_verifier = generate_code_verifier()
    now = datetime.now(UTC)

    # Remove this employee's old finished/expired sign-in attempts.
    await db.execute(
        delete(OAuthState).where(
            OAuthState.employee_id == employee_id,
            OAuthState.expires_at < now - timedelta(days=1),
        )
    )
    db.add(
        OAuthState(
            state=state,
            code_verifier=encrypt_token(code_verifier),
            employee_id=employee_id,
            expires_at=now + timedelta(minutes=settings.oauth_state_ttl_minutes),
        )
    )
    await db.commit()
    await event_service.log_event(db, "microsoft_connect_link_created", employee_id=employee_id)
    return microsoft_oauth_client.build_authorize_url(state, code_challenge_s256(code_verifier), email)


async def complete_sign_in(db: AsyncSession, code: str, state: str) -> Employee:
    """Handle Microsoft's callback: check state, swap code for tokens, verify identity, store."""
    saved = await _consume_state(db, state)
    if saved is None:
        await event_service.log_event(db, "microsoft_connect_failed", "failure", details={"reason": "bad_state"})
        raise MicrosoftAuthError(INVALID_LINK_MESSAGE)
    employee_id, code_verifier = saved

    employee = await db.get(Employee, employee_id)
    if employee is None or not employee.is_active:
        raise MicrosoftAuthError("This employee account is not active.")

    try:
        tokens = await microsoft_oauth_client.exchange_code(code, code_verifier)
        _verify_identity(tokens, employee)
    except MicrosoftAuthError as exc:
        await event_service.log_event(
            db, "microsoft_connect_failed", "failure", employee_id, {"reason": exc.code or str(exc)}
        )
        raise

    await _store_tokens(db, employee_id, tokens)
    await event_service.log_event(db, "microsoft_connected", employee_id=employee_id)
    return employee


async def record_sign_in_failure(db: AsyncSession, state: str | None, error: str) -> None:
    """Microsoft sent an error (e.g. the employee cancelled). Close the state and log it."""
    saved = await _consume_state(db, state) if state else None
    await event_service.log_event(
        db, "microsoft_connect_failed", "failure", saved[0] if saved else None, {"reason": error[:100]}
    )


async def get_valid_access_token(db: AsyncSession, employee_id: int) -> str | None:
    """Decrypted access token for this employee, refreshed if needed. None if not connected."""
    row = await _get_token_row(db, employee_id)
    if row is None:
        return None
    try:
        if row.expires_at - datetime.now(UTC) > REFRESH_MARGIN:
            return decrypt_token(row.access_token)
        return await _refresh(db, row)
    except ValueError:  # stored token cannot be decrypted (key changed or data altered)
        await _disconnect(db, row, "decrypt_failed")
        return None


async def _get_token_row(db: AsyncSession, employee_id: int) -> OAuthToken | None:
    return await db.scalar(
        select(OAuthToken).where(OAuthToken.employee_id == employee_id, OAuthToken.provider == PROVIDER)
    )


async def _refresh(db: AsyncSession, row: OAuthToken) -> str | None:
    if not row.refresh_token:
        await _disconnect(db, row, "no_refresh_token")
        return None
    try:
        tokens = await microsoft_oauth_client.refresh_tokens(decrypt_token(row.refresh_token))
    except MicrosoftAuthError as exc:
        if exc.code == "invalid_grant":  # refresh token expired or revoked: employee must sign in again
            await _disconnect(db, row, "invalid_grant")
            return None
        raise
    await _store_tokens(db, row.employee_id, tokens)
    await event_service.log_event(db, "token_refreshed", employee_id=row.employee_id)
    return tokens.access_token


async def _disconnect(db: AsyncSession, row: OAuthToken, reason: str) -> None:
    employee_id = row.employee_id
    await db.delete(row)
    await db.commit()
    await event_service.log_event(
        db, "microsoft_disconnected", "failure", employee_id, {"reason": reason}
    )


async def _consume_state(db: AsyncSession, state: str) -> tuple[int, str] | None:
    """Mark a state as used in one atomic step. None if unknown, expired or already used."""
    result = await db.execute(
        update(OAuthState)
        .where(
            OAuthState.state == state,
            OAuthState.used_at.is_(None),
            OAuthState.expires_at > func.now(),
        )
        .values(used_at=func.now())
        .returning(OAuthState.employee_id, OAuthState.code_verifier)
    )
    row = result.first()
    await db.commit()
    if not row:
        return None
    try:
        return row.employee_id, decrypt_token(row.code_verifier)
    except ValueError:  # an old plain-text row or a changed key: the sign-in link simply does not work
        return None


def _verify_identity(tokens: MicrosoftTokenResponse, employee: Employee) -> None:
    """Check the Microsoft account belongs to this employee (same tenant, same email)."""
    if not tokens.id_token:
        raise MicrosoftAuthError("Microsoft did not return an identity. Sign-in scopes need 'openid'.")
    # The id_token came straight from Microsoft over HTTPS, so reading its claims is enough here.
    claims = jwt.decode(tokens.id_token, options={"verify_signature": False})
    expected_tenant = settings.microsoft_tenant_id
    if expected_tenant == "consumers":  # personal accounts (Outlook.com): Microsoft reports this fixed tenant ID
        expected_tenant = PERSONAL_ACCOUNTS_TENANT_ID
    if claims.get("tid") != expected_tenant:
        raise MicrosoftAuthError("You signed in with an account from a different organisation.")
    signed_in_as = {
        _normalize_email(str(claims[key])) for key in ("preferred_username", "email", "upn") if claims.get(key)
    }
    if _normalize_email(employee.email) not in signed_in_as:
        raise MicrosoftAuthError("The Microsoft account you signed in with does not match your employee record.")


def _normalize_email(value: str) -> str:
    """Lowercase, and turn a guest login 'name_gmail.com#EXT#@tenant.onmicrosoft.com' into 'name@gmail.com'."""
    value = value.strip().lower()
    if "#ext#@" in value:
        name, _, domain = value.split("#ext#@")[0].rpartition("_")
        if name and domain:
            return f"{name}@{domain}"
    return value


async def _store_tokens(db: AsyncSession, employee_id: int, tokens: MicrosoftTokenResponse) -> None:
    """Encrypt and save tokens (one row per employee; updates if it already exists)."""
    now = datetime.now(UTC)
    values = {
        "access_token": encrypt_token(tokens.access_token),
        "scopes": tokens.scope,
        "expires_at": now + timedelta(seconds=tokens.expires_in),
        "updated_at": now,
    }
    if tokens.refresh_token:  # a refresh may not return a new one: keep the old one
        values["refresh_token"] = encrypt_token(tokens.refresh_token)

    stmt = insert(OAuthToken).values(employee_id=employee_id, provider=PROVIDER, **values)
    await db.execute(
        stmt.on_conflict_do_update(index_elements=["employee_id", "provider"], set_=values)
    )
    await db.commit()

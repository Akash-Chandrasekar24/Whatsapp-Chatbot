import logging
from urllib.parse import urlencode

import httpx
from pydantic import ValidationError

from app.core.config import settings
from app.core.exceptions import MicrosoftAuthError
from app.schemas.microsoft import MicrosoftTokenResponse

logger = logging.getLogger(__name__)


def build_authorize_url(state: str, code_challenge: str, login_hint: str) -> str:
    """The Microsoft sign-in page URL the employee opens in a browser."""
    params = {
        "client_id": settings.microsoft_client_id,
        "response_type": "code",
        "redirect_uri": settings.microsoft_redirect_uri,
        "response_mode": "query",
        "scope": settings.microsoft_scopes,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "login_hint": login_hint,
    }
    return f"{settings.microsoft_authorize_endpoint}?{urlencode(params)}"


async def exchange_code(code: str, code_verifier: str) -> MicrosoftTokenResponse:
    """Swap the authorization code for tokens (proves ownership with PKCE verifier + client secret)."""
    return await _request_tokens(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": settings.microsoft_redirect_uri,
            "code_verifier": code_verifier,
        }
    )


async def refresh_tokens(refresh_token: str) -> MicrosoftTokenResponse:
    """Get a new access token using the refresh token.

    No scope is sent on purpose: Microsoft then keeps the scopes the employee originally approved. Sending the
    current MICROSOFT_SCOPES would fail (invalid_grant) for everyone as soon as a new scope is added to the list.
    """
    return await _request_tokens({"grant_type": "refresh_token", "refresh_token": refresh_token})


async def _request_tokens(grant: dict[str, str]) -> MicrosoftTokenResponse:
    data = {
        "client_id": settings.microsoft_client_id,
        "client_secret": settings.microsoft_client_secret.get_secret_value(),
        **grant,
    }
    try:
        async with httpx.AsyncClient(timeout=30) as http:
            response = await http.post(settings.microsoft_token_endpoint, data=data)
    except httpx.HTTPError as exc:
        logger.warning("Microsoft token request failed: %s", type(exc).__name__)
        raise MicrosoftAuthError("Could not reach Microsoft. Please try again.") from exc

    if response.status_code != 200:
        error = response.json().get("error", "unknown_error") if response.content else "unknown_error"
        logger.warning("Microsoft token endpoint returned %d (%s)", response.status_code, error)
        raise MicrosoftAuthError("Microsoft did not accept the sign-in.", code=error)

    try:
        return MicrosoftTokenResponse.model_validate(response.json())
    except ValidationError as exc:
        raise MicrosoftAuthError("Microsoft returned an unexpected response.") from exc

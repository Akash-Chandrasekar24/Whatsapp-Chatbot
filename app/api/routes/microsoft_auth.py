import html
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import MicrosoftAuthError
from app.db.session import get_db
from app.services import oauth_service

router = APIRouter(prefix="/auth/microsoft", tags=["Microsoft sign-in"])

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>body{{font-family:system-ui,sans-serif;max-width:32rem;margin:15vh auto;padding:0 1rem;text-align:center}}</style>
</head><body><h2>{title}</h2><p>{message}</p></body></html>"""


def _page(title: str, message: str, status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(
        PAGE.format(title=html.escape(title), message=html.escape(message)),
        status_code=status_code,
        # The URL holds a one-time code: do not cache the page or leak the URL as a referrer.
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


@router.get("/callback", response_class=HTMLResponse, include_in_schema=False)
async def microsoft_callback(
    db: Annotated[AsyncSession, Depends(get_db)],
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> HTMLResponse:
    """Microsoft sends the employee back here after sign-in (or with `error` if they cancelled)."""
    if error:
        await oauth_service.record_sign_in_failure(db, state, error)
        return _page(
            "Sign-in not completed",
            "The sign-in was cancelled or Microsoft reported a problem. Ask the assistant for a new link to try again.",
            400,
        )
    if not code or not state:
        return _page("Sign-in failed", "The sign-in response was incomplete. Ask the assistant for a new link.", 400)

    try:
        await oauth_service.complete_sign_in(db, code, state)
    except MicrosoftAuthError as exc:
        return _page("Sign-in failed", str(exc), 400)
    return _page("Microsoft 365 connected", "You can close this tab and go back to the chat.")

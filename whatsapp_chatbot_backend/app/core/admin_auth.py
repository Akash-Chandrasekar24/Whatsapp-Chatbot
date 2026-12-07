"""Sign-in for the admin dashboard: one admin account from the settings, and a signed, expiring cookie."""

import hashlib
import hmac
import secrets
import time

from fastapi import HTTPException, Request, status

from app.core.config import settings

COOKIE = "gwc_admin"
CSRF_HEADER = ("x-requested-with", "gwc-admin")  # a browser will not add this to a cross-site form post


def _key() -> bytes:
    """Derived from the encryption key and the admin password, so changing the password signs everyone out."""
    secret = settings.admin_password.get_secret_value() if settings.admin_password else ""
    return hmac.new(settings.token_encryption_key.get_secret_value().encode(), b"admin-session|" + secret.encode(), hashlib.sha256).digest()


def _sign(payload: str) -> str:
    return hmac.new(_key(), payload.encode(), hashlib.sha256).hexdigest()


def check_credentials(username: str, password: str) -> bool:
    if settings.admin_password is None:
        return False
    user_ok = secrets.compare_digest(username.encode(), settings.admin_username.encode())
    password_ok = secrets.compare_digest(password.encode(), settings.admin_password.get_secret_value().encode())
    return user_ok and password_ok  # both are always compared, so the time taken does not say which was wrong


def new_session() -> str:
    payload = f"{settings.admin_username}|{int(time.time()) + settings.admin_session_hours * 3600}"
    return f"{payload}|{_sign(payload)}"


def session_user(cookie: str | None) -> str | None:
    """The admin's name if the cookie is genuine and not expired, else None."""
    try:
        user, expires, signature = (cookie or "").split("|")
        if secrets.compare_digest(signature, _sign(f"{user}|{expires}")) and int(expires) > time.time():
            return user
    except ValueError:
        pass
    return None


async def require_admin(request: Request) -> str:
    """Dependency for every /admin/api route."""
    if settings.admin_password is None:  # the dashboard is off: look like a route that does not exist
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    user = session_user(request.cookies.get(COOKIE))
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    if request.method not in ("GET", "HEAD") and request.headers.get(CSRF_HEADER[0]) != CSRF_HEADER[1]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing request header")
    return user

import base64
import hashlib
import hmac
import secrets

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

# Built at import time, so a bad TOKEN_ENCRYPTION_KEY stops the app at startup.
_fernet = Fernet(settings.token_encryption_key.get_secret_value())


def encrypt_token(plain_text: str) -> str:
    """Encrypt a token before it is stored in the database."""
    return _fernet.encrypt(plain_text.encode()).decode()


def decrypt_token(cipher_text: str) -> str:
    """Decrypt a stored token. Raises ValueError if the key is wrong or the data was changed."""
    try:
        return _fernet.decrypt(cipher_text.encode()).decode()
    except InvalidToken as exc:
        raise ValueError("Stored token could not be decrypted") from exc


def verify_whatsapp_signature(body: bytes, signature_header: str | None, app_secret: str) -> bool:
    """Check X-Hub-Signature-256: 'sha256=' + HMAC-SHA256(app secret, raw body)."""
    prefix = "sha256="
    if not signature_header or not signature_header.startswith(prefix):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header[len(prefix) :])


def generate_state() -> str:
    """Random OAuth state: ties the Microsoft callback to the sign-in we started."""
    return secrets.token_urlsafe(32)


def generate_code_verifier() -> str:
    """Random PKCE secret (86 characters). Stays on our server."""
    return secrets.token_urlsafe(64)


def code_challenge_s256(code_verifier: str) -> str:
    """PKCE challenge: base64url(SHA-256(verifier)). Safe to put in the login URL."""
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()

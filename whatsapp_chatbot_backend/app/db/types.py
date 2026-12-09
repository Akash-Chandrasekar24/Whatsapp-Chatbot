from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator

from app.core.security import decrypt_token, encrypt_token

FERNET_PREFIX = "gAAAAA"  # every Fernet token starts like this


class EncryptedText(TypeDecorator):
    """Text that is encrypted with the app's Fernet key before it goes to the database and decrypted when read.

    The database (Neon) only ever holds ciphertext, so someone with access to the tables cannot read the text.
    The key is TOKEN_ENCRYPTION_KEY from .env and never goes to the database. Encrypted columns cannot be searched
    or sorted in SQL.
    """

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: str | None, dialect) -> str | None:
        return None if value is None else encrypt_token(value)

    def process_result_value(self, value: str | None, dialect) -> str | None:
        if value is None or not value.startswith(FERNET_PREFIX):
            return value  # empty, or a row written before encryption was turned on
        return decrypt_token(value)

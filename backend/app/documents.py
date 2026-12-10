"""Integrity checks for encrypted, unmodified private document originals."""

import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken

from app.auth.security import AuthError
from app.storage import MAX_DOCUMENT_BYTES


def decode_document(settings, encrypted, expected_hash, size):
    try:
        data = Fernet(settings.encryption_key.encode()).decrypt(encrypted)
    except InvalidToken as error:
        raise AuthError("attachment_unavailable", 503) from error
    if (
        len(data) != size
        or len(data) > MAX_DOCUMENT_BYTES
        or not hmac.compare_digest(hashlib.sha256(data).hexdigest(), expected_hash)
    ):
        raise AuthError("attachment_unavailable", 503)
    return data

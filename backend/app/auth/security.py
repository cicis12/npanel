import hashlib
import hmac
import os
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet

# Explicit Argon2id defaults: 64 MiB, three iterations, one lane.
PASSWORDS = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=1)
DUMMY_HASH = PASSWORDS.hash(secrets.token_urlsafe(32))
AUTH_LOCK = 184726031


@dataclass(frozen=True)
class Settings:
    origin: str
    encryption_key: str
    token_pepper: str
    secure_cookies: bool = True

    def __post_init__(self):
        parsed = urlsplit(self.origin)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.path
            or parsed.query
            or parsed.fragment
            or parsed.username
        ):
            raise ValueError("APP_ORIGIN must be an origin without path or credentials")
        if self.secure_cookies and parsed.scheme != "https":
            raise ValueError("Secure cookies require an HTTPS APP_ORIGIN")
        if not self.secure_cookies and parsed.hostname not in {"localhost", "127.0.0.1"}:
            raise ValueError("Insecure development cookies are restricted to localhost")
        Fernet(self.encryption_key.encode())
        if len(self.token_pepper) < 32:
            raise ValueError("AUTH_TOKEN_PEPPER must have at least 32 characters")

    @classmethod
    def from_env(cls):
        return cls(
            origin=os.environ["APP_ORIGIN"],
            encryption_key=os.environ["AUTH_ENCRYPTION_KEY"],
            token_pepper=os.environ["AUTH_TOKEN_PEPPER"],
            secure_cookies=os.environ.get("AUTH_SECURE_COOKIES", "true").lower() != "false",
        )

    @property
    def cookie_name(self):
        return "__Host-npanel_session" if self.secure_cookies else "npanel_session"

    def digest(self, value: str) -> str:
        return hmac.new(self.token_pepper.encode(), value.encode(), hashlib.sha256).hexdigest()

    def encrypt(self, secret: str) -> str:
        return Fernet(self.encryption_key.encode()).encrypt(secret.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        return Fernet(self.encryption_key.encode()).decrypt(ciphertext.encode()).decode()


class AuthError(Exception):
    def __init__(self, code: str, status: int = 400):
        self.code, self.status = code, status


def now():
    return datetime.now(UTC)


def token():
    return secrets.token_urlsafe(32)


def hash_password(password: str) -> str:
    if not 15 <= len(password) <= 128:
        raise AuthError("password_length")
    return PASSWORDS.hash(password)


def verify_password(password: str, stored: str | None) -> bool:
    try:
        valid = PASSWORDS.verify(stored or DUMMY_HASH, password)
        return valid and stored is not None
    except (VerificationError, InvalidHashError):
        return False


def matching_totp_step(secret: str, code: str, last_step: int | None) -> int | None:
    if len(code) != 6 or not code.isascii() or not code.isdigit():
        return None
    current = int(now().timestamp()) // 30
    totp = pyotp.TOTP(secret)
    for step in (current, current - 1, current + 1):
        if (last_step is None or step > last_step) and hmac.compare_digest(
            totp.at(step * 30), code
        ):
            return step
    return None

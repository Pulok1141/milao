"""Passwords, one-time codes, session tokens and webhook signatures."""

import base64
import hashlib
import hmac
import secrets
import struct
import time

from cryptography.exceptions import InvalidKey
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

WEBHOOK_TOLERANCE_SECONDS = 300
MIN_PASSWORD = 10
CODE_SECONDS = 30
# Argon2id: three passes over 19 MiB on one lane. OWASP asks for at least two.
ARGON = {"iterations": 3, "lanes": 1, "memory_cost": 19 * 1024}
_EASY = ("password", "12345678", "qwerty", "iloveyou", "bangladesh", "milao")
_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # none that look alike


def hash_password(password: str) -> str:
    hasher = Argon2id(salt=secrets.token_bytes(16), length=32, **ARGON)
    return hasher.derive_phc_encoded(password.encode())


def unusable_hash() -> str:
    """Matches no password, yet takes as long to check as a real one."""
    salt, digest = (_plain_base64(secrets.token_bytes(n)) for n in (16, 32))
    return f"{_todays_work()}{salt}${digest}"


def check_password(password: str, stored: str) -> bool:
    if stored.startswith("$argon2id$"):
        try:
            Argon2id.verify_phc_encoded(password.encode(), stored)
        except InvalidKey:
            return False
        return True
    # Milao 1.0 stored a scrypt salt and digest.
    salt, digest = stored.split("$")
    actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return hmac.compare_digest(actual.hex(), digest)


def is_outdated(stored: str) -> bool:
    """Hashed with less work than we use today, so hash it again at the next sign-in."""
    return not stored.startswith(_todays_work())


def _todays_work() -> str:
    return "$argon2id$v=19$m={memory_cost},t={iterations},p={lanes}$".format(**ARGON)


def _plain_base64(data: bytes) -> str:
    return base64.b64encode(data).decode().rstrip("=")


def weakness(password: str, email: str) -> str | None:
    """Why this password is not good enough: "short", "easy", or None if it is fine."""
    if len(password) < MIN_PASSWORD:
        return "short"
    plain = password.lower()
    name = email.split("@")[0].lower()
    guessable = len(set(plain)) < 5 or any(plain.startswith(word) for word in _EASY)
    return "easy" if guessable or (len(name) > 3 and name in plain) else None


def random_code(groups: int = 3, size: int = 4) -> str:
    """Easy to read out and type: `K7QM-2XWP-9RTB`."""
    return "-".join("".join(secrets.choice(_LETTERS) for _ in range(size)) for _ in range(groups))


# --- sessions ----------------------------------------------------------------


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    """Only this is stored, so a copy of the database signs nobody in."""
    return hashlib.sha256(token.encode()).hexdigest()


# --- one-time codes (RFC 6238), as shown by any authenticator app --------------


def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def totp(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    start = digest[-1] & 15
    number = struct.unpack(">I", digest[start : start + 4])[0] & 0x7FFFFFFF
    return f"{number % 10**6:06d}"


def totp_step(secret: str, code: str, last_used: int, now: float | None = None) -> int | None:
    """The time step this code belongs to, or None. One step either side is allowed
    for slow clocks, and a step that was already used is refused."""
    current = int((time.time() if now is None else now) // CODE_SECONDS)
    for step in (current, current - 1, current + 1):
        if step > last_used and hmac.compare_digest(totp(secret, step).encode(), code.encode()):
            return step
    return None


# --- webhooks -----------------------------------------------------------------


def sign_webhook(body: bytes, timestamp: int, secret: str) -> str:
    return hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


def webhook_is_genuine(body: bytes, timestamp: str, signature: str, secret: str) -> bool:
    """The timestamp is signed too, so an old message cannot be replayed later."""
    if not (timestamp.isascii() and timestamp.isdigit() and signature.isascii()):
        return False
    if abs(time.time() - int(timestamp)) > WEBHOOK_TOLERANCE_SECONDS:
        return False
    return hmac.compare_digest(sign_webhook(body, int(timestamp), secret), signature)

"""Encryption for whatever identifies a customer.

Phone numbers, case evidence and two-step secrets are sealed with AES-256-GCM
before they reach the database, so a stolen copy of the database, or a backup of
it, does not contain them in readable form.

Several keys may be given. The first one seals; all of them can open. That is what
lets a key be replaced without a moment of downtime (see `milao rotate-keys`).
"""

import base64
import hashlib
import hmac
import json
import os
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import Text, TypeDecorator

NONCE_BYTES = 12
KEY_BYTES = 32


class KeyProblem(Exception):
    """A key is missing or malformed, or none of the keys open this value."""


def new_key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(KEY_BYTES)).decode()


def _derive(master: bytes, purpose: str) -> bytes:
    return HKDF(SHA256(), KEY_BYTES, None, f"milao/{purpose}".encode()).derive(master)


class _Key:
    def __init__(self, text: str):
        try:
            master = base64.b64decode(text.strip(), altchars=b"-_", validate=True)
        except ValueError:
            master = b""
        if len(master) != KEY_BYTES:
            raise KeyProblem("An encryption key must come from `milao keys`.")
        self.cipher = AESGCM(_derive(master, "seal"))
        self.index = _derive(master, "index")
        self.id = hashlib.sha256(_derive(master, "id")).hexdigest()[:8]


class Vault:
    def __init__(self, keys: tuple[str, ...]):
        if not keys:
            raise KeyProblem("There is no encryption key.")
        self._keys = [_Key(k) for k in keys]
        self._by_id = {k.id: k for k in self._keys}

    def seal_bytes(self, data: bytes, purpose: str) -> tuple[str, bytes]:
        key = self._keys[0]
        nonce = os.urandom(NONCE_BYTES)
        # The purpose is authenticated too: a value cannot be moved to another column.
        return key.id, nonce + key.cipher.encrypt(nonce, data, purpose.encode())

    def open_bytes(self, key_id: str, sealed: bytes, purpose: str) -> bytes:
        key = self._by_id.get(key_id)
        if key is None:
            raise KeyProblem("This was sealed with a key that Milao was not given.")
        try:
            return key.cipher.decrypt(sealed[:NONCE_BYTES], sealed[NONCE_BYTES:], purpose.encode())
        except InvalidTag:
            raise KeyProblem("A sealed value was changed after it was written.") from None

    def seal(self, text: str, purpose: str) -> str:
        key_id, sealed = self.seal_bytes(text.encode(), purpose)
        return f"v1.{key_id}.{base64.b64encode(sealed).decode()}"

    def open(self, sealed: str, purpose: str) -> str:
        version, key_id, body = sealed.split(".", 2)
        if version != "v1":
            raise KeyProblem("This was sealed by a newer Milao.")
        return self.open_bytes(key_id, base64.b64decode(body), purpose).decode()

    def fingerprint(self, text: str, purpose: str) -> list[str]:
        """Recognise a value again without storing it. One per key, current key first."""
        message = f"{purpose}:{text}".encode()
        return [hmac.new(k.index, message, hashlib.sha256).hexdigest() for k in self._keys]


_vault: Vault | None = None


def use(vault: Vault) -> None:
    """Set the keys for this process. Database columns have no other way to be told."""
    global _vault
    _vault = vault


def vault() -> Vault:
    if _vault is None:
        raise KeyProblem("The encryption keys were not loaded.")
    return _vault


class Sealed(TypeDecorator):
    """Text that is readable in Python and encrypted in the database."""

    impl = Text
    cache_ok = True

    def __init__(self, purpose: str):
        super().__init__()
        self.purpose = purpose

    def process_bind_param(self, value, dialect):
        return vault().seal(value, self.purpose) if value else value

    def process_result_value(self, value, dialect):
        return vault().open(value, self.purpose) if value else value


class SealedJSON(Sealed):
    cache_ok = True

    def process_bind_param(self, value, dialect):
        text = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
        return vault().seal(text, self.purpose)

    def process_result_value(self, value, dialect):
        return json.loads(vault().open(value, self.purpose)) if value else {}

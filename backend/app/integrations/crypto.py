"""Encryption of Instagram access tokens at rest.

Dev and test use a local Fernet key (CTP_TOKEN_ENCRYPTION_KEY). Production swaps in a Cloud
KMS-backed cipher with the same two methods; tokens are never sent to the web app.
"""

from __future__ import annotations

from typing import Protocol

from cryptography.fernet import Fernet

from app.config import get_settings


class TokenCipher(Protocol):
    def encrypt(self, plaintext: str) -> bytes: ...
    def decrypt(self, ciphertext: bytes) -> str: ...


class FernetCipher:
    def __init__(self, key: str | bytes):
        self._f = Fernet(key)

    def encrypt(self, plaintext: str) -> bytes:
        return self._f.encrypt(plaintext.encode())

    def decrypt(self, ciphertext: bytes) -> str:
        return self._f.decrypt(ciphertext).decode()


_dev_key: bytes | None = None


def get_cipher() -> TokenCipher:
    global _dev_key
    s = get_settings()
    if s.token_encryption_key:
        return FernetCipher(s.token_encryption_key)
    if s.env == "prod":
        raise RuntimeError("CTP_TOKEN_ENCRYPTION_KEY (or KMS) must be configured in prod")
    if _dev_key is None:
        _dev_key = Fernet.generate_key()  # ephemeral: dev tokens do not survive a restart
    return FernetCipher(_dev_key)

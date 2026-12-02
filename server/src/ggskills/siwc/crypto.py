"""Encrypts visitors' ChatGPT tokens at rest (Fernet: AES-128-CBC with HMAC-SHA256)."""

from cryptography.fernet import Fernet, InvalidToken


class TokenDecryptError(Exception):
    """The stored token can't be decrypted with this key (wrong or rotated key, or corrupt data)."""


def encrypt(key: str, plaintext: str) -> bytes:
    return Fernet(key.encode()).encrypt(plaintext.encode())


def decrypt(key: str, blob: bytes) -> str:
    try:
        return Fernet(key.encode()).decrypt(blob).decode()
    except InvalidToken as e:
        raise TokenDecryptError("stored ChatGPT token can't be decrypted with this key") from e

import pytest
from cryptography.fernet import Fernet

from ggskills.siwc.crypto import TokenDecryptError, decrypt, encrypt

KEY = Fernet.generate_key().decode()


def test_round_trip():
    blob = encrypt(KEY, "secret-access-token")
    assert isinstance(blob, bytes)
    assert b"secret-access-token" not in blob
    assert decrypt(KEY, blob) == "secret-access-token"


def test_wrong_key_fails():
    blob = encrypt(KEY, "secret-access-token")
    with pytest.raises(TokenDecryptError):
        decrypt(Fernet.generate_key().decode(), blob)

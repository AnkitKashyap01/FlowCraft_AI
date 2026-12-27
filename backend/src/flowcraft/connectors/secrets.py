import json

from cryptography.fernet import Fernet, InvalidToken

from flowcraft.api.errors import ApiError
from flowcraft.core.config import Settings


def encryption(settings: Settings) -> Fernet:
    if settings.connection_encryption_key is not None:
        try:
            return Fernet(settings.connection_encryption_key.get_secret_value().encode("ascii"))
        except (ValueError, UnicodeError):
            pass
    raise ApiError(503, "encryption_needs_setup", "Configure the connection encryption key.")


def encrypt_secret(settings: Settings, value: dict) -> str:
    return encryption(settings).encrypt(json.dumps(value).encode("utf-8")).decode("ascii")


def decrypt_secret(settings: Settings, ciphertext: str) -> dict:
    try:
        return json.loads(encryption(settings).decrypt(ciphertext.encode("ascii")))
    except (InvalidToken, UnicodeError, ValueError) as error:
        raise ApiError(
            409, "connection_unreadable", "Reconnect this account before use."
        ) from error

"""Separate release signing keys from export storage encryption keys."""

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


def signing_key(seed_hex):
    try:
        seed = bytes.fromhex(seed_hex)
        if len(seed) != 32 or len(set(seed)) < 12:
            raise ValueError
        return Ed25519PrivateKey.from_private_bytes(seed)
    except ValueError:
        raise ValueError("Set REPORT_SIGNING_KEY to a randomly generated 32-byte hex Ed25519 seed.") from None


def verification_key(public_hex):
    return Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex))


def export_cipher(key):
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeError):
        raise ValueError("Set EXPORT_ENCRYPTION_KEY to an independent Fernet key.") from None

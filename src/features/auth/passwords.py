"""Salted PBKDF2-SHA256 password hashing (standard library only).

Stored format: ``pbkdf2_sha256$<iterations>$<salt hex>$<hash hex>``. The iteration
count is stored with each hash, so it can be raised later without breaking
existing passwords.
"""

from functools import lru_cache
import hashlib
import hmac
import secrets
from typing import Optional

ALGORITHM = "pbkdf2_sha256"
DEFAULT_ITERATIONS = 200_000
_SALT_BYTES = 16


def _derive(password: str, salt: bytes, iterations: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)


def hash_password(password: str, iterations: Optional[int] = None) -> str:
    """Return a salted hash string for storage."""
    iterations = iterations or DEFAULT_ITERATIONS
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = _derive(password, salt, iterations)
    return f"{ALGORITHM}${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Check a password against a stored hash in constant time."""
    try:
        algorithm, iterations_text, salt_hex, digest_hex = stored_hash.split("$")
        if algorithm != ALGORITHM:
            return False
        digest = _derive(password, bytes.fromhex(salt_hex), int(iterations_text))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


@lru_cache(maxsize=1)
def dummy_hash() -> str:
    """A throwaway hash, so checking an unknown username costs the same time as a real one."""
    return hash_password(secrets.token_hex(8))

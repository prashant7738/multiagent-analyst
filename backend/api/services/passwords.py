"""Password hashing with scrypt (standard library — no native extension needed).

Hashes are stored as ``scrypt$<n>$<r>$<p>$<salt_b64>$<hash_b64>`` so the work
factor can be raised later. Hashes created by the previous implementation
(passlib ``$pbkdf2-sha256$``) still verify, and ``verify_password`` reports that
they should be upgraded so the caller can rehash on the next successful login.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

_N = 2**14
_R = 8
_P = 1
_DKLEN = 32
_SALT_BYTES = 16
_MAXMEM = 64 * 1024 * 1024


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=_DKLEN, maxmem=_MAXMEM
    )


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = _scrypt(password, salt, _N, _R, _P)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(digest)}"


# A real hash to verify against when the account doesn't exist, so a login for an
# unknown email costs the same as one for a known email (no user enumeration by timing).
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def verify_password(password: str, stored: str | None) -> tuple[bool, bool]:
    """Return ``(is_valid, needs_rehash)``."""
    if not stored:
        verify_password(password, _DUMMY_HASH)
        return False, False

    if stored.startswith("scrypt$"):
        try:
            _, n, r, p, salt_b64, hash_b64 = stored.split("$")
            n_i, r_i, p_i = int(n), int(r), int(p)
            salt = base64.b64decode(salt_b64)
            expected = base64.b64decode(hash_b64)
            actual = _scrypt(password, salt, n_i, r_i, p_i)
        except (ValueError, TypeError):
            return False, False
        valid = hmac.compare_digest(actual, expected)
        return valid, valid and (n_i, r_i, p_i) != (_N, _R, _P)

    if stored.startswith("$pbkdf2-sha256$"):
        valid = _verify_legacy_pbkdf2(password, stored)
        return valid, valid
    return False, False


def _ab64_decode(value: str) -> bytes:
    """passlib's "adapted base64": '.' stands in for '+' and padding is omitted."""
    value = value.replace(".", "+")
    return base64.b64decode(value + "=" * (-len(value) % 4))


def _verify_legacy_pbkdf2(password: str, stored: str) -> bool:
    """Verify hashes written by the old passlib ``pbkdf2_sha256`` scheme (no passlib needed)."""
    try:
        _, _, rounds, salt, checksum = stored.split("$")
        expected = _ab64_decode(checksum)
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), _ab64_decode(salt), int(rounds), dklen=len(expected)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)

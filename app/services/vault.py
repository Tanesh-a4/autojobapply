"""Local and cloud secrets vault (AJA_SECRET_KEY Fernet, Windows DPAPI, or obfuscated fallback)."""

from __future__ import annotations

import base64
import hashlib
import os
from typing import Any

_FERNET_PREFIX = "fernet:"
_DPAPI_PREFIX = "dpapi:"
_OBF_PREFIX = "obf:"

try:
    from cryptography.fernet import Fernet  # type: ignore

    _HAS_FERNET = True
except Exception:
    Fernet = None  # type: ignore
    _HAS_FERNET = False

try:
    import win32crypt  # type: ignore

    _HAS_DPAPI = True
except Exception:
    win32crypt = None
    _HAS_DPAPI = False


def _get_fernet() -> Any:
    secret_key = (os.getenv("AJA_SECRET_KEY") or os.getenv("SECRET_KEY") or "").strip()
    if not secret_key or not _HAS_FERNET or Fernet is None:
        return None
    digest = hashlib.sha256(f"autojobapply-vault:{secret_key}".encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def protect_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    fernet = _get_fernet()
    if fernet is not None:
        token = fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")
        return _FERNET_PREFIX + token

    raw = plaintext.encode("utf-8")
    if _HAS_DPAPI:
        try:
            blob = win32crypt.CryptProtectData(raw, "AutoJobApplySecret", None, None, None, 0)
            return _DPAPI_PREFIX + base64.b64encode(blob).decode("ascii")
        except Exception:
            pass
    # Fallback reversible encoding when neither AJA_SECRET_KEY nor DPAPI is available
    salt = os.urandom(8)
    xored = bytes(b ^ salt[i % len(salt)] for i, b in enumerate(raw))
    return _OBF_PREFIX + base64.b64encode(salt + xored).decode("ascii")


def unprotect_secret(stored: str) -> str:
    if not stored:
        return ""
    if stored.startswith(_FERNET_PREFIX):
        fernet = _get_fernet()
        if fernet is None:
            return ""
        try:
            return fernet.decrypt(stored[len(_FERNET_PREFIX) :].encode("ascii")).decode("utf-8")
        except Exception:
            return ""
    if stored.startswith(_DPAPI_PREFIX):
        if not _HAS_DPAPI:
            return ""
        try:
            blob = base64.b64decode(stored[len(_DPAPI_PREFIX) :])
            _desc, plain = win32crypt.CryptUnprotectData(blob, None, None, None, 0)
            return plain.decode("utf-8")
        except Exception:
            return ""
    if stored.startswith(_OBF_PREFIX):
        try:
            data = base64.b64decode(stored[len(_OBF_PREFIX) :])
            salt, xored = data[:8], data[8:]
            raw = bytes(b ^ salt[i % len(salt)] for i, b in enumerate(xored))
            return raw.decode("utf-8")
        except Exception:
            return ""
    return stored


def mask_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    if len(plaintext) <= 6:
        return "••••••"
    return plaintext[:2] + "••••••" + plaintext[-4:]


def vault_backend_name() -> str:
    if _get_fernet() is not None:
        return "Fernet AES-HMAC (AJA_SECRET_KEY)"
    if _HAS_DPAPI:
        return "Windows DPAPI (OS-encrypted)"
    return "Local obfuscated storage"

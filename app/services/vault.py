"""Local secrets vault using Windows DPAPI (win32crypt) when available, with safe obfuscated fallback."""

from __future__ import annotations

import base64
import os

_DPAPI_PREFIX = "dpapi:"
_OBF_PREFIX = "obf:"

try:
    import win32crypt  # type: ignore

    _HAS_DPAPI = True
except Exception:
    win32crypt = None
    _HAS_DPAPI = False


def protect_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    raw = plaintext.encode("utf-8")
    if _HAS_DPAPI:
        try:
            blob = win32crypt.CryptProtectData(raw, "AutoJobApplySecret", None, None, None, 0)
            return _DPAPI_PREFIX + base64.b64encode(blob).decode("ascii")
        except Exception:
            pass
    # Fallback reversible encoding when DPAPI is unavailable (e.g., non-Windows)
    salt = os.urandom(8)
    xored = bytes(b ^ salt[i % len(salt)] for i, b in enumerate(raw))
    return _OBF_PREFIX + base64.b64encode(salt + xored).decode("ascii")


def unprotect_secret(stored: str) -> str:
    if not stored:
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
    return "Windows DPAPI (OS-encrypted)" if _HAS_DPAPI else "Local obfuscated storage"

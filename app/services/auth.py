"""User authentication, scrypt password hashing, and session management."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from app.db import get_conn, seed_user_workspace, utc_now

SESSION_COOKIE_NAME = "aja_session"
SESSION_TTL_DAYS = 14


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"scrypt${base64.b64encode(salt).decode('ascii')}${base64.b64encode(dk).decode('ascii')}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt_b64, dk_b64 = stored_hash.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(dk_b64)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_session(user_id: int) -> str:
    raw_token = secrets.token_urlsafe(32)
    token_hash = _hash_token(raw_token)
    now = utc_now()
    expires = (datetime.now(timezone.utc) + timedelta(days=SESSION_TTL_DAYS)).isoformat()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
            (token_hash, user_id, expires, now),
        )
    return raw_token


def delete_session(raw_token: str) -> None:
    if not raw_token:
        return
    with get_conn() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(raw_token),))


def get_user_by_token(raw_token: str) -> dict[str, Any] | None:
    if not raw_token:
        return None
    token_hash = _hash_token(raw_token)
    now = utc_now()
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.email, u.full_name, u.role, u.is_active, s.expires_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ?
            """,
            (token_hash,),
        ).fetchone()
        if not row or not row["is_active"]:
            return None
        if row["expires_at"] <= now:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
            return None
    return {
        "id": row["id"],
        "email": row["email"],
        "full_name": row["full_name"],
        "role": row["role"],
    }


def register_user(email: str, password: str, full_name: str) -> tuple[dict[str, Any], str]:
    norm_email = email.strip().lower()
    clean_name = full_name.strip()
    if "@" not in norm_email or "." not in norm_email.split("@", 1)[-1]:
        raise ValueError("Please enter a valid email address.")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters.")
    if not clean_name:
        raise ValueError("Full name is required.")

    now = utc_now()
    pw_hash = hash_password(password)
    with get_conn() as conn:
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (norm_email,)).fetchone()
        if existing:
            raise ValueError("An account with this email already exists.")
        user_count = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        role = "admin" if user_count == 0 else "user"
        cur = conn.execute(
            "INSERT INTO users (email, full_name, password_hash, role, is_active, created_at, updated_at) VALUES (?, ?, ?, ?, 1, ?, ?)",
            (norm_email, clean_name, pw_hash, role, now, now),
        )
        user_id = cur.lastrowid

    seed_user_workspace(user_id=user_id, full_name=clean_name, email=norm_email)
    token = create_session(user_id)
    return {"id": user_id, "email": norm_email, "full_name": clean_name, "role": role}, token


def login_user(email: str, password: str) -> tuple[dict[str, Any], str]:
    norm_email = email.strip().lower()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (norm_email,)).fetchone()
    if not row or not row["is_active"] or not verify_password(password, row["password_hash"]):
        raise ValueError("Invalid email or password.")

    seed_user_workspace(user_id=row["id"], full_name=row["full_name"], email=row["email"])
    token = create_session(row["id"])
    return {
        "id": row["id"],
        "email": row["email"],
        "full_name": row["full_name"],
        "role": row["role"],
    }, token

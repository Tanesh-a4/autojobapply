"""Optional SMTP notification helper for AutoJobApply."""

from __future__ import annotations

import smtplib
from email.message import EmailMessage
from typing import Any


def send_approval_notification(
    connections: dict[str, Any],
    subject: str,
    body: str,
) -> dict[str, Any]:
    if not connections.get("smtp_enabled"):
        return {"ok": False, "skipped": True, "message": "SMTP notifications disabled."}

    host = (connections.get("smtp_host") or "").strip()
    port = int(connections.get("smtp_port") or 587)
    user = (connections.get("smtp_username") or "").strip()
    password = (connections.get("smtp_password") or "").strip()
    to_addr = (connections.get("notify_email") or user).strip()

    if not host or not user or not password or not to_addr:
        return {"ok": False, "message": "SMTP host, username, password, and recipient email are required."}

    msg = EmailMessage()
    msg["From"] = user
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        with smtplib.SMTP(host, port, timeout=15) as server:
            server.starttls()
            server.login(user, password)
            server.send_message(msg)
        return {"ok": True, "message": f"Notification email sent to {to_addr}."}
    except Exception as exc:
        return {"ok": False, "message": str(exc)}
